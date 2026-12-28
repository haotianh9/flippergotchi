#!/usr/bin/env python3
"""Inventory, archive, verify, and restore-verify local gitignored/untracked originals.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

Strictly read-only with respect to the source repository:
- Discovers all gitignored and untracked files via Git (`git ls-files`) so no
  original research, experiment, learning, private, or local-config file outside
  Git is missed prior to a destructive Git history rewrite.
- Excludes only pure regenerable caches/build outputs (`.tooling/`, `__pycache__/`,
  `.pytest_cache/`, `*.pyc`, `*.pyo`, `.sconsign*`, firmware/top-level `build/`
  and `dist/`, `compile_commands.json`, OS thumbnail files) and clean nested Git
  repositories (recorded explicitly in the manifest with HEAD + dirty status so
  nothing is silently omitted).
- Writes a ZIP archive outside the repository alongside a SHA-256 manifest JSON
  and a `.sha256` checksum sidecar.
- Supports full clean-directory extraction and 100% file-count + SHA-256 parity
  verification against both the manifest and the live source tree, with optional
  clean removal of the temporary restoration directory.

SAFETY GUARANTEE: Raw file contents are NEVER printed to stdout or embedded in
receipts. Keep the resulting archive and manifest strictly outside Git on
protected offline storage.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

SCHEMA_VERSION = "1.0.0"
CHUNK_SIZE = 1024 * 1024  # 1 MiB streaming hash/copy chunks

# Directory names that represent pure regenerable caches/environments anywhere.
EXCLUDED_DIR_NAMES = frozenset({
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "node_modules",
    ".venv",
    "venv",
})

# File name globs representing pure regenerable bytecode, SCons, or OS metadata.
EXCLUDED_FILE_GLOBS = (
    "*.pyc",
    "*.pyo",
    ".sconsign*",
    ".DS_Store",
    "Thumbs.db",
)

# Exact repo-relative regenerable files.
EXCLUDED_EXACT_PATHS = frozenset({
    "firmware/flipper_app/.vscode/compile_commands.json",
})

# Anchored regenerable top-level or toolchain/build directory prefixes.
EXCLUDED_PREFIXES = (
    (".tooling/", "regenerable_local_toolchain"),
    ("build/", "regenerable_build_output"),
    ("dist/", "regenerable_build_output"),
    ("firmware/flipper_app/dist/", "regenerable_build_output"),
    ("firmware/esp32_firmware/build/", "regenerable_build_output"),
    ("firmware/esp32_firmware/managed_components/", "regenerable_managed_components"),
)


def _git_bytes(repo: Path, *args: str) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed with exit code {proc.returncode}")
    return proc.stdout


def _repo_root(path: Path) -> Path:
    top = _git_bytes(path.resolve(), "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
    return Path(top).resolve()


def _validate_rel_posix(rel: str) -> PurePosixPath:
    if not rel or "\\" in rel or ":" in rel or "\x00" in rel:
        raise ValueError(f"unsafe relative path: {rel!r}")
    p = PurePosixPath(rel)
    if p.is_absolute() or not p.parts or any(part in ("", ".", "..", ".git") for part in p.parts):
        raise ValueError(f"unsafe relative path: {rel!r}")
    return p


def _safe_join(root: Path, rel: str) -> Path:
    p = _validate_rel_posix(rel)
    root_resolved = root.resolve()
    target = root_resolved.joinpath(*p.parts)
    if not target.resolve().is_relative_to(root_resolved):
        raise ValueError(f"path escapes destination root: {rel!r}")
    # Ensure no intermediate parent inside root is a symlink.
    cur = root_resolved
    for part in p.parts[:-1]:
        cur = cur / part
        if cur.exists() and cur.is_symlink():
            raise ValueError(f"symlink directory encountered under root: {rel!r}")
    return target


def _ensure_outside_repo(target: Path, repo: Path, label: str) -> None:
    repo_res = repo.resolve()
    target_res = target.resolve()
    if target_res == repo_res or target_res.is_relative_to(repo_res) or repo_res.is_relative_to(target_res):
        raise ValueError(f"{label} must be strictly outside the Git repository")


def sha256_file(path: Path) -> tuple[int, str]:
    h = hashlib.sha256()
    total = 0
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
            total += len(chunk)
    return total, h.hexdigest()


def sha256_stream(stream: Any) -> tuple[int, str]:
    h = hashlib.sha256()
    total = 0
    while True:
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        h.update(chunk)
        total += len(chunk)
    return total, h.hexdigest()


def classify_exclusion(rel_posix: str) -> str | None:
    """Return exclusion reason string if rel_posix is a pure regenerable cache/build output, else None."""
    norm = rel_posix
    while norm.startswith("./"):
        norm = norm[2:]
    norm = norm.lstrip("/")
    if norm in EXCLUDED_EXACT_PATHS:
        return "regenerable_ide_compile_db"
    for prefix, reason in EXCLUDED_PREFIXES:
        if norm.startswith(prefix):
            return reason
    parts = PurePosixPath(norm).parts
    if not parts:
        return "empty_path"
    # Excluded cache directories anywhere in tree.
    for part in parts[:-1]:
        if part in EXCLUDED_DIR_NAMES:
            return f"regenerable_cache_dir:{part}"
    # Firmware build directories (`firmware/**/build/**` or `firmware/esp32_firmware/unified/build_*/**`).
    if parts[0] == "firmware":
        for part in parts[1:-1]:
            if part == "build" or part.startswith("build_"):
                return "regenerable_firmware_build_output"
    name = parts[-1]
    for pat in EXCLUDED_FILE_GLOBS:
        if fnmatch.fnmatch(name, pat):
            return f"regenerable_file_pattern:{pat}"
    return None


def categorize_path(rel_posix: str) -> str:
    """Group archived repo-relative paths into coarse audit categories."""
    parts = PurePosixPath(rel_posix).parts
    if not parts:
        return "other"
    top = parts[0]
    if top in {"experiments", "learning", "private", "pentest", "out", "release", "docs"}:
        return top
    if top == "tmp":
        if len(parts) >= 2 and parts[1] in {"runs", "archive", "esp_flasher"}:
            return f"tmp/{parts[1]}"
        return "tmp"
    if top == ".agents":
        return "local_agent_state"
    if top == ".workbuddy-ai":
        return ".workbuddy-ai"
    if top.startswith("."):
        return "local_config"
    return top


def _inspect_nested_git_repo(repo: Path, rel_dir: str) -> dict[str, Any]:
    rel_clean = rel_dir.rstrip("/")
    nested_path = repo / rel_clean
    info: dict[str, Any] = {
        "path": rel_clean,
        "head": "unknown",
        "dirty_entries": -1,
        "clean": False,
    }
    try:
        head = _git_bytes(nested_path, "rev-parse", "HEAD").decode("ascii", "replace").strip()
        status = _git_bytes(nested_path, "status", "--porcelain", "-z")
        dirty_count = sum(1 for item in status.split(b"\0") if item)
        info["head"] = head
        info["dirty_entries"] = dirty_count
        info["clean"] = dirty_count == 0
    except RuntimeError:
        pass
    return info


def collect_local_originals(repo: Path) -> dict[str, Any]:
    """Inventory all gitignored and untracked files in `repo` (strictly read-only)."""
    repo = _repo_root(repo)
    head = _git_bytes(repo, "rev-parse", "HEAD").decode("ascii").strip()

    ignored_raw = _git_bytes(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    untracked_raw = _git_bytes(repo, "ls-files", "--others", "--exclude-standard", "-z")

    candidates: dict[str, str] = {}
    for entry in ignored_raw.split(b"\0"):
        if entry:
            candidates[entry.decode("utf-8", "surrogateescape")] = "ignored"
    for entry in untracked_raw.split(b"\0"):
        if entry:
            rel = entry.decode("utf-8", "surrogateescape")
            candidates.setdefault(rel, "untracked")

    included: list[dict[str, Any]] = []
    excluded_by_reason: collections.Counter[str] = collections.Counter()
    excluded_bytes_by_reason: collections.Counter[int | str] = collections.Counter()
    excluded_nested_repos: list[dict[str, Any]] = []
    excluded_symlinks: list[str] = []
    by_category_counts: collections.Counter[str] = collections.Counter()
    by_category_bytes: collections.Counter[str] = collections.Counter()
    by_source_kind: collections.Counter[str] = collections.Counter()

    for rel in sorted(candidates):
        kind = candidates[rel]
        if rel.endswith("/"):
            clean_dir = rel.rstrip("/")
            target_dir = repo / clean_dir
            if (target_dir / ".git").exists():
                excluded_nested_repos.append(_inspect_nested_git_repo(repo, clean_dir))
            else:
                excluded_by_reason["empty_or_untraversed_dir"] += 1
            continue

        _validate_rel_posix(rel)
        fpath = repo / rel
        if fpath.is_symlink():
            excluded_symlinks.append(rel)
            continue
        if not fpath.is_file():
            continue

        reason = classify_exclusion(rel)
        size = fpath.stat().st_size
        if reason is not None:
            excluded_by_reason[reason] += 1
            excluded_bytes_by_reason[reason] += size
            continue

        cat = categorize_path(rel)
        included.append({
            "path": rel,
            "size": size,
            "category": cat,
            "source_kind": kind,
        })
        by_category_counts[cat] += 1
        by_category_bytes[cat] += size
        by_source_kind[kind] += 1

    return {
        "schema_version": SCHEMA_VERSION,
        "source_head": head,
        "included_count": len(included),
        "included_bytes": sum(x["size"] for x in included),
        "by_source_kind": dict(sorted(by_source_kind.items())),
        "by_category": {
            k: {"files": by_category_counts[k], "bytes": by_category_bytes[k]}
            for k in sorted(by_category_counts)
        },
        "excluded_summary": {
            "total_files": sum(excluded_by_reason.values()),
            "total_bytes": sum(int(v) for v in excluded_bytes_by_reason.values()),
            "by_reason": {
                k: {"files": excluded_by_reason[k], "bytes": int(excluded_bytes_by_reason[k])}
                for k in sorted(excluded_by_reason)
            },
        },
        "excluded_nested_repos": excluded_nested_repos,
        "excluded_symlink_count": len(excluded_symlinks),
        "files": included,
    }


def _default_manifest_path(archive_path: Path) -> Path:
    return archive_path.with_suffix(".manifest.json")


def _default_sha256_path(archive_path: Path) -> Path:
    return archive_path.with_suffix(".sha256")


def create_backup(
    repo: Path,
    archive_path: Path,
    *,
    manifest_path: Path | None = None,
    sha256_path: Path | None = None,
    compression: str = "deflated",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create verified ZIP archive + manifest JSON + .sha256 sidecar outside `repo`."""
    repo = _repo_root(repo)
    archive_path = archive_path.resolve()
    manifest_path = (manifest_path or _default_manifest_path(archive_path)).resolve()
    sha256_path = (sha256_path or _default_sha256_path(archive_path)).resolve()

    _ensure_outside_repo(archive_path, repo, "archive path")
    _ensure_outside_repo(manifest_path, repo, "manifest path")
    _ensure_outside_repo(sha256_path, repo, "sha256 path")

    if not overwrite:
        for p in (archive_path, manifest_path, sha256_path):
            if p.exists():
                raise FileExistsError(f"destination already exists (use --overwrite to replace): {p.name}")

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    sha256_path.parent.mkdir(parents=True, exist_ok=True)

    inv = collect_local_originals(repo)
    comp = zipfile.ZIP_DEFLATED if compression == "deflated" else zipfile.ZIP_STORED

    file_records: list[dict[str, Any]] = []
    tmp_archive = archive_path.with_suffix(archive_path.suffix + ".tmp")
    if tmp_archive.exists():
        tmp_archive.unlink()

    try:
        with zipfile.ZipFile(tmp_archive, mode="w", compression=comp, allowZip64=True) as zf:
            for item in inv["files"]:
                rel = item["path"]
                src = repo / rel
                if src.is_symlink() or not src.is_file():
                    raise RuntimeError(f"source file disappeared or became non-regular during backup: {rel}")
                st = src.stat()
                dt = datetime.datetime.fromtimestamp(st.st_mtime, tz=datetime.timezone.utc)
                zip_dt = (
                    max(1980, min(2107, dt.year)),
                    dt.month,
                    dt.day,
                    dt.hour,
                    dt.minute,
                    dt.second,
                )
                zinfo = zipfile.ZipInfo(filename=rel, date_time=zip_dt)
                zinfo.compress_type = comp
                zinfo.external_attr = (st.st_mode & 0xFFFF) << 16

                h = hashlib.sha256()
                written = 0
                with src.open("rb") as src_f, zf.open(zinfo, mode="w", force_zip64=True) as dst_f:
                    while True:
                        chunk = src_f.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        h.update(chunk)
                        dst_f.write(chunk)
                        written += len(chunk)

                digest = h.hexdigest()
                # Confirm source did not mutate while streaming.
                recheck_size, recheck_digest = sha256_file(src)
                if recheck_size != written or recheck_digest != digest:
                    raise RuntimeError(f"source file changed during backup: {rel}")

                file_records.append({
                    "path": rel,
                    "size": written,
                    "sha256": digest,
                    "category": item["category"],
                    "source_kind": item["source_kind"],
                })
        tmp_archive.replace(archive_path)
    except Exception:
        if tmp_archive.exists():
            tmp_archive.unlink()
        raise

    archive_size, archive_sha = sha256_file(archive_path)
    created_utc = datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "verified": True,
        "created_utc": created_utc,
        "source_head": inv["source_head"],
        "archive_name": archive_path.name,
        "archive_size_bytes": archive_size,
        "archive_sha256": archive_sha,
        "compression": compression,
        "file_count": len(file_records),
        "total_uncompressed_bytes": sum(r["size"] for r in file_records),
        "by_source_kind": inv["by_source_kind"],
        "by_category": inv["by_category"],
        "excluded_summary": inv["excluded_summary"],
        "excluded_nested_repos": inv["excluded_nested_repos"],
        "excluded_symlink_count": inv["excluded_symlink_count"],
        "files": file_records,
    }
    manifest_text = json.dumps(manifest, indent=2, ensure_ascii=True) + "\n"
    manifest_path.write_text(manifest_text, encoding="utf-8")
    _, manifest_sha = sha256_file(manifest_path)

    sidecar_lines = [
        f"{archive_sha}  {archive_path.name}",
        f"{manifest_sha}  {manifest_path.name}",
    ]
    sha256_path.write_text("\n".join(sidecar_lines) + "\n", encoding="ascii")

    return {
        "schema_version": SCHEMA_VERSION,
        "action": "backup",
        "source_head": inv["source_head"],
        "archive_name": archive_path.name,
        "archive_size_bytes": archive_size,
        "archive_sha256": archive_sha,
        "manifest_name": manifest_path.name,
        "manifest_sha256": manifest_sha,
        "sha256_file": sha256_path.name,
        "file_count": len(file_records),
        "total_uncompressed_bytes": manifest["total_uncompressed_bytes"],
        "by_category": manifest["by_category"],
        "excluded_summary": manifest["excluded_summary"],
        "excluded_nested_repos": manifest["excluded_nested_repos"],
        "excluded_symlink_count": manifest["excluded_symlink_count"],
    }


def _load_and_check_manifest_and_sidecar(
    archive_path: Path,
    manifest_path: Path,
    sha256_path: Path | None,
) -> tuple[dict[str, Any], str, str]:
    archive_path = archive_path.resolve()
    manifest_path = manifest_path.resolve()
    if not archive_path.is_file():
        raise FileNotFoundError(f"archive not found: {archive_path.name}")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest not found: {manifest_path.name}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("verified") is not True:
        raise RuntimeError("manifest missing verified=true marker")

    archive_size, archive_sha = sha256_file(archive_path)
    _, manifest_sha = sha256_file(manifest_path)

    if archive_size != manifest.get("archive_size_bytes"):
        raise RuntimeError("archive byte size does not match manifest")
    if archive_sha != manifest.get("archive_sha256"):
        raise RuntimeError("archive SHA-256 does not match manifest")

    if sha256_path is not None and sha256_path.exists():
        expected: dict[str, str] = {}
        for raw_line in sha256_path.read_text(encoding="ascii").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            if len(parts) != 2:
                raise RuntimeError("malformed .sha256 sidecar line")
            expected[parts[1].strip()] = parts[0].strip().lower()
        if expected.get(archive_path.name) != archive_sha:
            raise RuntimeError("archive SHA-256 does not match .sha256 sidecar")
        if manifest_path.name in expected and expected[manifest_path.name] != manifest_sha:
            raise RuntimeError("manifest SHA-256 does not match .sha256 sidecar")

    return manifest, archive_sha, manifest_sha


def verify_archive(
    archive_path: Path,
    *,
    manifest_path: Path | None = None,
    sha256_path: Path | None = None,
    compare_source: Path | None = None,
) -> dict[str, Any]:
    """Verify archive sidecar, manifest, and every member SHA-256 inside the ZIP."""
    archive_path = archive_path.resolve()
    manifest_path = (manifest_path or _default_manifest_path(archive_path)).resolve()
    sha256_path = (sha256_path or _default_sha256_path(archive_path)).resolve()
    manifest, archive_sha, manifest_sha = _load_and_check_manifest_and_sidecar(
        archive_path, manifest_path, sha256_path if sha256_path.exists() else None
    )

    expected_files = {row["path"]: row for row in manifest["files"]}
    if len(expected_files) != manifest["file_count"]:
        raise RuntimeError("manifest file_count does not match unique file rows")

    source_root = _repo_root(compare_source) if compare_source is not None else None
    source_checked = 0
    mismatches: list[dict[str, str]] = []
    verified_bytes = 0

    with zipfile.ZipFile(archive_path, mode="r") as zf:
        members = [zi.filename for zi in zf.infolist() if not zi.is_dir()]
        if len(members) != len(set(members)):
            raise RuntimeError("duplicate member paths found inside archive")
        member_set = set(members)
        missing = sorted(set(expected_files) - member_set)
        extra = sorted(member_set - set(expected_files))
        for p in missing:
            mismatches.append({"path": p, "error": "missing_from_archive"})
        for p in extra:
            mismatches.append({"path": p, "error": "unexpected_archive_member"})

        for rel in sorted(expected_files):
            if rel not in member_set:
                continue
            _validate_rel_posix(rel)
            row = expected_files[rel]
            with zf.open(rel, mode="r") as stream:
                sz, dig = sha256_stream(stream)
            verified_bytes += sz
            if sz != row["size"] or dig != row["sha256"]:
                mismatches.append({"path": rel, "error": "archive_member_sha256_mismatch"})
                continue
            if source_root is not None:
                src = source_root / rel
                if not src.is_file() or src.is_symlink():
                    mismatches.append({"path": rel, "error": "source_file_missing"})
                else:
                    s_sz, s_dig = sha256_file(src)
                    source_checked += 1
                    if s_sz != row["size"] or s_dig != row["sha256"]:
                        mismatches.append({"path": rel, "error": "source_parity_mismatch"})

    return {
        "schema_version": SCHEMA_VERSION,
        "action": "verify",
        "verified": len(mismatches) == 0,
        "archive_name": archive_path.name,
        "archive_sha256": archive_sha,
        "manifest_sha256": manifest_sha,
        "file_count_expected": manifest["file_count"],
        "file_count_verified": len(expected_files) - len(mismatches),
        "total_bytes_verified": verified_bytes,
        "source_parity_checked": source_root is not None,
        "source_files_checked": source_checked,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:25],
    }


def restore_and_verify(
    archive_path: Path,
    restore_dir: Path,
    *,
    manifest_path: Path | None = None,
    sha256_path: Path | None = None,
    compare_source: Path | None = None,
    cleanup: bool = False,
) -> dict[str, Any]:
    """Extract archive into a clean directory, verify 100% file-count & SHA-256 parity, optionally remove temp dir."""
    archive_path = archive_path.resolve()
    restore_dir = restore_dir.resolve()
    manifest_path = (manifest_path or _default_manifest_path(archive_path)).resolve()
    sha256_path = (sha256_path or _default_sha256_path(archive_path)).resolve()

    source_root = _repo_root(compare_source) if compare_source is not None else None
    if source_root is not None:
        _ensure_outside_repo(restore_dir, source_root, "restore directory")

    if restore_dir.exists():
        if any(restore_dir.iterdir()):
            raise FileExistsError(f"restore directory must be absent or empty: {restore_dir}")
    else:
        restore_dir.mkdir(parents=True, exist_ok=False)

    manifest, archive_sha, manifest_sha = _load_and_check_manifest_and_sidecar(
        archive_path, manifest_path, sha256_path if sha256_path.exists() else None
    )
    expected_files = {row["path"]: row for row in manifest["files"]}

    extracted_count = 0
    mismatches: list[dict[str, str]] = []
    source_checked = 0
    verified_bytes = 0

    try:
        with zipfile.ZipFile(archive_path, mode="r") as zf:
            for zinfo in zf.infolist():
                if zinfo.is_dir():
                    continue
                rel = zinfo.filename
                dst = _safe_join(restore_dir, rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(zinfo, mode="r") as src_s, dst.open("wb") as dst_f:
                    shutil.copyfileobj(src_s, dst_f, length=CHUNK_SIZE)
                extracted_count += 1

        # Independently walk restored tree on disk.
        disk_files: set[str] = set()
        for dirpath, _dirnames, filenames in os.walk(restore_dir, followlinks=False):
            here = Path(dirpath)
            for fname in filenames:
                fp = here / fname
                if fp.is_symlink():
                    mismatches.append({"path": fp.relative_to(restore_dir).as_posix(), "error": "unexpected_symlink"})
                    continue
                disk_files.add(fp.relative_to(restore_dir).as_posix())

        missing = sorted(set(expected_files) - disk_files)
        extra = sorted(disk_files - set(expected_files))
        for p in missing:
            mismatches.append({"path": p, "error": "missing_after_restore"})
        for p in extra:
            mismatches.append({"path": p, "error": "unexpected_restored_file"})

        for rel in sorted(expected_files):
            if rel not in disk_files:
                continue
            row = expected_files[rel]
            restored_file = _safe_join(restore_dir, rel)
            r_sz, r_dig = sha256_file(restored_file)
            verified_bytes += r_sz
            if r_sz != row["size"] or r_dig != row["sha256"]:
                mismatches.append({"path": rel, "error": "restored_file_sha256_mismatch"})
                continue
            if source_root is not None:
                src_file = source_root / rel
                if not src_file.is_file() or src_file.is_symlink():
                    mismatches.append({"path": rel, "error": "source_file_missing"})
                else:
                    s_sz, s_dig = sha256_file(src_file)
                    source_checked += 1
                    if s_sz != r_sz or s_dig != r_dig:
                        mismatches.append({"path": rel, "error": "source_vs_restored_sha256_mismatch"})
    finally:
        cleaned_up = False
        if cleanup and restore_dir.exists():
            shutil.rmtree(restore_dir)
            cleaned_up = not restore_dir.exists()

    verified_ok = (
        len(mismatches) == 0
        and len(disk_files) == manifest["file_count"]
        and extracted_count == manifest["file_count"]
        and (source_root is None or source_checked == manifest["file_count"])
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "action": "restore-verify",
        "verified": verified_ok,
        "verified_utc": datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_head": manifest.get("source_head"),
        "archive_name": archive_path.name,
        "archive_size_bytes": manifest.get("archive_size_bytes"),
        "archive_sha256": archive_sha,
        "manifest_sha256": manifest_sha,
        "expected_file_count": manifest["file_count"],
        "extracted_file_count": extracted_count,
        "restored_disk_file_count": len(disk_files),
        "total_bytes_verified": verified_bytes,
        "source_parity_checked": source_root is not None,
        "source_files_verified": source_checked,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:25],
        "cleanup_requested": cleanup,
        "cleanup_completed": cleaned_up,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    subs = ap.add_subparsers(dest="command", required=True)

    p_inv = subs.add_parser("inventory", help="Inventory local gitignored/untracked originals (read-only)")
    p_inv.add_argument("--repo", type=Path, default=Path.cwd(), help="Source Git repository path")
    p_inv.add_argument("--json-out", type=Path, default=None, help="Optional JSON inventory output path (outside repo)")

    p_bak = subs.add_parser("backup", help="Create verified ZIP archive + manifest JSON + .sha256 sidecar")
    p_bak.add_argument("--repo", type=Path, default=Path.cwd(), help="Source Git repository path")
    p_bak.add_argument("--out", type=Path, required=True, help="Output .zip archive path (strictly outside repo)")
    p_bak.add_argument("--manifest", type=Path, default=None, help="Optional manifest JSON path")
    p_bak.add_argument("--sha256-out", type=Path, default=None, help="Optional .sha256 checksum sidecar path")
    p_bak.add_argument("--compression", choices=("deflated", "stored"), default="deflated")
    p_bak.add_argument("--overwrite", action="store_true", help="Overwrite existing output archive/manifest/sha256")

    p_ver = subs.add_parser("verify", help="Verify archive sidecar, manifest, and member SHA-256 digests")
    p_ver.add_argument("--archive", type=Path, required=True, help="Path to .zip archive")
    p_ver.add_argument("--manifest", type=Path, default=None, help="Optional manifest JSON path")
    p_ver.add_argument("--sha256-file", type=Path, default=None, help="Optional .sha256 sidecar path")
    p_ver.add_argument("--compare-source", type=Path, default=None, help="Optional source repo to verify live SHA-256 parity")

    p_rst = subs.add_parser("restore-verify", help="Extract archive into temp dir, verify 100% SHA-256 parity, optionally clean up")
    p_rst.add_argument("--archive", type=Path, required=True, help="Path to .zip archive")
    p_rst.add_argument("--restore-dir", type=Path, required=True, help="Empty or absent directory for clean extraction")
    p_rst.add_argument("--manifest", type=Path, default=None, help="Optional manifest JSON path")
    p_rst.add_argument("--sha256-file", type=Path, default=None, help="Optional .sha256 sidecar path")
    p_rst.add_argument("--compare-source", type=Path, default=None, help="Optional source repo to verify 100% SHA-256 parity")
    p_rst.add_argument("--cleanup", action="store_true", help="Remove temporary restore directory after verification")
    p_rst.add_argument("--receipt-out", type=Path, default=None, help="Optional JSON receipt output path")

    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "inventory":
            inv = collect_local_originals(args.repo)
            summary = {k: v for k, v in inv.items() if k != "files"}
            if args.json_out is not None:
                _ensure_outside_repo(args.json_out, _repo_root(args.repo), "inventory json output")
                args.json_out.parent.mkdir(parents=True, exist_ok=True)
                args.json_out.write_text(json.dumps(inv, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
            print(json.dumps(summary, indent=2, ensure_ascii=True))
            return 0

        if args.command == "backup":
            res = create_backup(
                args.repo,
                args.out,
                manifest_path=args.manifest,
                sha256_path=args.sha256_out,
                compression=args.compression,
                overwrite=args.overwrite,
            )
            print(json.dumps(res, indent=2, ensure_ascii=True))
            return 0

        if args.command == "verify":
            res = verify_archive(
                args.archive,
                manifest_path=args.manifest,
                sha256_path=args.sha256_file,
                compare_source=args.compare_source,
            )
            print(json.dumps(res, indent=2, ensure_ascii=True))
            return 0 if res["verified"] else 1

        if args.command == "restore-verify":
            res = restore_and_verify(
                args.archive,
                args.restore_dir,
                manifest_path=args.manifest,
                sha256_path=args.sha256_file,
                compare_source=args.compare_source,
                cleanup=args.cleanup,
            )
            if args.receipt_out is not None:
                if args.compare_source is not None:
                    _ensure_outside_repo(args.receipt_out, _repo_root(args.compare_source), "receipt output")
                args.receipt_out.parent.mkdir(parents=True, exist_ok=True)
                args.receipt_out.write_text(json.dumps(res, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
            print(json.dumps(res, indent=2, ensure_ascii=True))
            return 0 if res["verified"] else 1

    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        print(f"ERROR ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
