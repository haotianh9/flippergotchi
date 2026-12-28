#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Preserve local research data before syncing or rewriting Git history.

No network operations, deletion, history rewrite, or overwrite. The destination
must be a new directory outside the checkout on protected local storage.
This tool does not encrypt data or guarantee coverage of external directories,
unreachable Git objects, symlinks, or local repositories nested in the checkout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys

DEFAULT_ROOTS = (
    "experiments", "learning", "pentest", "docs/generated",
    ".agents", ".workbuddy-ai", "out", "tmp", "release", "private",
)
RAW_SUFFIXES = {".log", ".ndjson", ".jsonl", ".pcap", ".pcapng", ".csv", ".iq", ".raw", ".part"}

def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        # Never include stderr or private filenames/values in console output.
        raise RuntimeError("local Git operation failed; backup/restore not verified")
    return result.stdout

def safe_path(root, rel):
    p = PurePosixPath(rel)
    if (p.is_absolute() or not p.parts or any(x in (".", "..", ".git") for x in p.parts)
            or "\\" in rel or ":" in rel):
        raise ValueError("unsafe repository-relative path")
    target = root.joinpath(*p.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("path escapes local root")
    for x in (target, *target.parents):
        if x == root:
            break
        if x.is_symlink():
            raise ValueError("symlink requires separate manual preservation")
    return target

def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def verified_copy(src, dst):
    if not src.is_file() or src.is_symlink():
        raise ValueError("nonregular source requires manual preservation")
    digest = sha(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as i, dst.open("xb") as o:
        shutil.copyfileobj(i, o)
    if sha(dst) != digest or sha(src) != digest:
        raise RuntimeError("source changed or copy verification failed")
    return {"size": dst.stat().st_size, "sha256": digest}

def refs(repo):
    return git(repo, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()

def collect(repo, extra):
    result = set()
    for rel in (*DEFAULT_ROOTS, *extra):
        p = safe_path(repo, rel)
        if not p.exists():
            continue
        if p.is_file():
            result.add(p.relative_to(repo).as_posix())
            continue
        for directory, dirs, names in os.walk(p, followlinks=False):
            here = Path(directory)
            # Do not silently copy nested Git object stores or symlinked data.
            if ".git" in dirs or ".git" in names:
                raise RuntimeError("nested repository in evidence roots; archive it separately")
            if any((here / d).is_symlink() for d in dirs):
                raise RuntimeError("symlink in evidence roots; archive it separately")
            for name in names:
                f = here / name
                if f.is_symlink():
                    raise RuntimeError("symlink in evidence roots; archive it separately")
                result.add(f.relative_to(repo).as_posix())
    # Preserve uncommitted current source/data changes as well. A gitlink is not
    # a regular file; its independent upstream worktree is not part of this archive.
    changed = git(repo, "ls-files", "-m", "-o", "--exclude-standard", "-z")
    for raw in changed.split(b"\0"):
        if raw:
            rel = os.fsdecode(raw)
            p = safe_path(repo, rel)
            if p.is_file():
                result.add(rel)
    return sorted(result)

def backup(repo, destination, extra):
    destination = destination.resolve()
    if destination.is_relative_to(repo) or repo.is_relative_to(destination):
        raise ValueError("choose a new backup directory outside the checkout")
    if git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise RuntimeError("full clone required")
    files = collect(repo, extra)
    before = refs(repo)
    head = git(repo, "rev-parse", "HEAD").decode("ascii").strip()
    destination.mkdir(parents=True, exist_ok=False)
    bundle = destination / "history.bundle"
    mirror = destination / "recovery.git"
    git(repo, "bundle", "create", str(bundle), "--all", "HEAD")
    git(repo, "bundle", "verify", str(bundle))
    git(repo, "clone", "--mirror", str(bundle), str(mirror))
    git(mirror, "fsck", "--full", "--no-reflogs")
    if sorted(refs(mirror)) != sorted(before):
        raise RuntimeError("independent recovery mirror refs do not match")
    git(mirror, "cat-file", "-e", head + "^{commit}")
    records = []
    for rel in files:
        src = safe_path(repo, rel)
        dst = safe_path(destination / "worktree", rel)
        records.append({"path": rel, **verified_copy(src, dst)})
    if refs(repo) != before or git(repo, "rev-parse", "HEAD").decode("ascii").strip() != head:
        raise RuntimeError("repository changed during backup; run again into a new directory")
    manifest = {"verified": True, "head": head, "bundle_sha256": sha(bundle),
                "ref_count": len(before), "worktree_files": records}
    (destination / "backup-manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print("Verified local backup: %d refs, %d current files; no files removed." % (len(before), len(records)))
    print("Keep the bundle, recovery mirror and manifest private on protected storage.")

def read_manifest(backup_dir):
    manifest = json.loads((backup_dir / "backup-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("verified") is not True:
        raise RuntimeError("backup verification marker missing")
    if sha(backup_dir / "history.bundle") != manifest["bundle_sha256"]:
        raise RuntimeError("backup bundle integrity check failed")
    return manifest

def raw_restore_path(rel):
    p = PurePosixPath(rel)
    # Restore raw evidence only. Keep old device profiles, target exports and
    # credentials in the protected backup, not in an operational configuration.
    if not rel.startswith(("experiments/", "learning/", "pentest/", "out/", "tmp/runs/")):
        return False
    if p.name.startswith("wifi_profiles") or p.name in {"active_targets.txt", "router_speed_test.txt"}:
        return False
    return p.suffix.lower() in RAW_SUFFIXES or p.name == "start_debug.txt"

def ignored_untracked(repo, rel):
    if git(repo, "ls-files", "--", rel):
        return False
    p = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", "--", rel],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return p.returncode == 0

def restore_raw(repo, backup_dir):
    manifest = read_manifest(backup_dir)
    restored, skipped = 0, 0
    for row in manifest["worktree_files"]:
        rel = row["path"]
        if not raw_restore_path(rel):
            continue
        dst = safe_path(repo, rel)
        if dst.exists() or not ignored_untracked(repo, rel):
            skipped += 1
            continue
        src = safe_path(backup_dir / "worktree", rel)
        if sha(src) != row["sha256"] or src.stat().st_size != row["size"]:
            raise RuntimeError("backup file integrity check failed")
        verified_copy(src, dst)
        restored += 1
    print("Restored %d absent ignored raw files; %d existing/nonignored paths skipped." % (restored, skipped))

def private_history_path(rel):
    p = PurePosixPath(rel)
    if rel.startswith(("tests/fixtures/", "vendor/")) or rel == "learning/notes/c2_owned_link/data/handshake_audit/selfcheck.hc22000":
        return False
    if rel.startswith(".agents/") and not rel.startswith(".agents/skills/"):
        return True
    if rel.startswith(("private/", ".workbuddy-ai/memory/", ".workbuddy-ai/tmp_", "out/", "tmp/", "release/")):
        return True
    if p.name.startswith("wifi_profiles") and p.suffix.lower() not in {".c", ".h", ".cpp", ".hpp", ".py", ".md"}:
        return True
    if p.name == ".env" or (p.name.startswith(".env.") and p.name != ".env.example") or p.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}:
        return True
    if rel.startswith(("experiments/", "learning/", "pentest/")):
        return raw_restore_path(rel) or p.name in {"active_targets.txt", "router_speed_test.txt"} or p.suffix.lower() == ".hc22000"
    return False

def latest_historical_file(mirror, rel):
    # The bundle contains all reachable versions. This helper selects the most
    # recent available regular-file version for convenient local extraction.
    for commit in git(mirror, "log", "--all", "--format=%H", "--", rel).decode("ascii").splitlines():
        tree = git(mirror, "ls-tree", "-z", commit, "--", rel)
        for record in tree.split(b"\0"):
            header, sep, name = record.partition(b"\t")
            if sep and os.fsdecode(name) == rel and header.startswith((b"100644 blob ", b"100755 blob ")):
                oid = header.split()[-1].decode("ascii")
                return commit, git(mirror, "cat-file", "blob", oid)
    return None

def write_payload(dst, payload):
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("xb") as f:
        f.write(payload)
    if sha(dst) != hashlib.sha256(payload).hexdigest():
        raise RuntimeError("recovery verification failed")

def recover_history(repo, backup_dir, restore_original_raw=False):
    read_manifest(backup_dir)
    mirror = backup_dir / "recovery.git"
    git(mirror, "fsck", "--full", "--no-reflogs")
    data = git(mirror, "log", "--all", "--format=", "--name-only", "--no-renames", "-z")
    paths = sorted({os.fsdecode(x).strip("\n") for x in data.split(b"\0") if x.strip(b"\n")})
    archived, restored, skipped = 0, 0, 0
    for rel in paths:
        if not private_history_path(rel):
            continue
        dst_rel = "private/recovered-history/" + rel
        dst = safe_path(repo, dst_rel)
        if not ignored_untracked(repo, dst_rel):
            raise RuntimeError("private recovered-history destination is not ignored")
        historical = latest_historical_file(mirror, rel)
        if historical is None:
            skipped += 1
            continue
        _, payload = historical
        if not dst.exists():
            write_payload(dst, payload)
            archived += 1
        else:
            skipped += 1
        if restore_original_raw and raw_restore_path(rel):
            original = safe_path(repo, rel)
            if not original.exists() and ignored_untracked(repo, rel):
                # Prefer the archived live worktree when it has already been
                # restored. Never replace a newer local file with old history.
                write_payload(original, payload)
                restored += 1
    print("Historical private files recovered: %d; absent ignored raw paths restored: %d; skipped: %d." % (archived, restored, skipped))
    print("All older reachable versions remain in the independent local backup.")

def recover_file(repo, backup_dir, ref, rel):
    read_manifest(backup_dir)
    mirror = backup_dir / "recovery.git"
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", ref):
        raise ValueError("use an exact historical commit SHA")
    commit = git(mirror, "rev-parse", "--verify", ref + "^{commit}").decode("ascii").strip()
    # Check relative path before forming Git's object selector.
    safe_path(repo, rel)
    dst_rel = "private/recovered/" + commit + "/" + rel
    dst = safe_path(repo, dst_rel)
    if dst.exists() or not ignored_untracked(repo, dst_rel):
        raise RuntimeError("recovery requires an absent gitignored untracked destination")
    spec = commit + ":" + rel
    if git(mirror, "cat-file", "-t", spec).strip() != b"blob":
        raise ValueError("only a regular historical file can be recovered")
    payload = git(mirror, "cat-file", "blob", spec)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("xb") as f:
        f.write(payload)
    if sha(dst) != hashlib.sha256(payload).hexdigest():
        raise RuntimeError("recovery verification failed")
    print("Historical file recovered under ignored private/recovered; no tracked path changed.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    subs = parser.add_subparsers(dest="action", required=True)
    b = subs.add_parser("backup")
    b.add_argument("--destination", type=Path, required=True)
    b.add_argument("--include", action="append", default=[], help="additional repo-relative data root")
    s = subs.add_parser("restore-raw")
    s.add_argument("--backup", type=Path, required=True)
    h = subs.add_parser("recover-history")
    h.add_argument("--backup", type=Path, required=True)
    h.add_argument("--restore-original-raw", action="store_true", help="also restore absent ignored raw evidence at original paths")
    f = subs.add_parser("recover-file")
    f.add_argument("--backup", type=Path, required=True)
    f.add_argument("--ref", required=True)
    f.add_argument("--path", required=True)
    args = parser.parse_args()
    try:
        # Best effort on POSIX; Windows users must select protected storage.
        os.umask(0o077)
        repo = Path(os.fsdecode(git(args.repo.resolve(), "rev-parse", "--show-toplevel")).strip()).resolve()
        if args.action == "backup":
            backup(repo, args.destination, args.include)
        elif args.action == "restore-raw":
            restore_raw(repo, args.backup.resolve())
        elif args.action == "recover-history":
            recover_history(repo, args.backup.resolve(), args.restore_original_raw)
        else:
            recover_file(repo, args.backup.resolve(), args.ref, args.path)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError) as exc:
        # Generic failure only; exceptions can contain actual personal paths.
        print("Private preservation did not complete (%s). No cleanup or history rewrite performed." % type(exc).__name__, file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
