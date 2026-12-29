#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Rebuild the 57 mm backpack in a separate directory. No printer connection."""
from pathlib import Path
import argparse
import json
import os
import shutil
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
SCAD = HERE.parent / "cad" / "openscad" / "Backpack.scad"
PROFILE = HERE / "profiles"
DEFAULT_STUDIO = (
    r"C:\Program Files\Bambu Studio\bambu-studio.exe"
    if os.name == "nt"
    else "/Applications/BambuStudio.app/Contents/MacOS/BambuStudio"
)
STUDIO = os.environ.get("BAMBU_STUDIO", DEFAULT_STUDIO)
PARTS = {"clip": "01_Clip", "base": "02_Base_57", "lid": "Lid_57_Thick"}
FIT = {"board_gauge": "PCB_57", "clip_sample": "Clip_section",
       "sma_gauge": "SMA_6p8", "depth_gauge": "Depth_21"}
# Preserve the original A1 sequential positions. Do the clip last.
KIT = [("lid", 60, 187), ("base", 196, 187), ("clip", 128, 59)]
GAUGES = [("board_gauge", 95, 128), ("clip_sample", 141, 146),
          ("sma_gauge", 131, 117), ("depth_gauge", 154, 111)]


def run(args, cwd):
    proc = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace")
    if proc.returncode:
        raise RuntimeError(f"{args[0]} failed ({proc.returncode})\n{proc.stdout[-2500:]}")


def render(temp, output):
    # npm ci runs only in the temporary build folder. Leave local installs untouched.
    for filename in ("package.json", "package-lock.json", "scad.mjs"):
        shutil.copyfile(HERE / filename, temp / filename)
    npm_cmd = shutil.which("npm") or "npm"
    node_cmd = shutil.which("node") or "node"
    run([npm_cmd, "ci", "--prefer-offline", "--no-audit", "--no-fund", "--ignore-scripts"], temp)
    (output / "stl").mkdir(parents=True, exist_ok=True)
    meshes = {}
    for part, name in {**PARTS, **FIT}.items():
        target = (output / "stl" if part in PARTS else temp) / (name + ".stl")
        run([node_cmd, temp / "scad.mjs", SCAD, target, f'part="{part}"'], temp)
        meshes[part] = target
        print("OpenSCAD", name, flush=True)
    return meshes


def mesh_at(source, cx, cy, rotate):
    """Read binary STL triangles, index exact vertices and place on the XY bed."""
    table, faces = {}, []
    for row in struct.iter_unpack("<12fH", source.read_bytes()[84:]):
        face = []
        for i in (3, 6, 9):
            x, y, z = row[i:i+3]
            v = (-y, x, z) if rotate else (x, y, z)
            face.append(table.setdefault(v, len(table)))
        faces.append(face)
    xs, ys, zs = zip(*table)
    dx = cx - (min(xs) + max(xs))/2
    dy = cy - (min(ys) + max(ys))/2
    dz = -min(zs)
    return [(x+dx, y+dy, z+dz) for x, y, z in table], faces


def make_plate(target, layout, meshes):
    """Write a portable 3MF geometry plate with an independent object per part."""
    root = ET.Element("model", {"unit": "millimeter", "xml:lang": "en-US",
                      "xmlns": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"})
    ET.SubElement(root, "metadata", name="Title").text = target.stem
    ET.SubElement(root, "metadata", name="Designer").text = "BDizzle / MisterBeaver snap profiles, adapted for S3 + Flipper Zero"
    ET.SubElement(root, "metadata", name="LicenseTerms").text = "CC BY-NC-SA per original model terms. See hardware/s3_backpack/ATTRIBUTION.md"
    resources = ET.SubElement(root, "resources")
    build = ET.SubElement(root, "build")
    for idx, (part, x, y) in enumerate(layout, 1):
        source = meshes[part]
        vertices, faces = mesh_at(source, x, y, part == "clip")
        obj = ET.SubElement(resources, "object", type="model", id=str(idx), name=source.stem)
        mesh = ET.SubElement(obj, "mesh")
        vv = ET.SubElement(mesh, "vertices")
        for a, b, c in vertices:
            ET.SubElement(vv, "vertex", x=f"{a:.10f}", y=f"{b:.10f}", z=f"{c:.10f}")
        tt = ET.SubElement(mesh, "triangles")
        for a, b, c in faces:
            ET.SubElement(tt, "triangle", v1=str(a), v2=str(b), v3=str(c))
        ET.SubElement(build, "item", objectid=str(idx))
    with ZipFile(target, "w", ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
                   '</Relationships>')
        z.writestr("3D/3dmodel.model", ET.tostring(root, encoding="utf-8", xml_declaration=True))


def lid_settings(source, dest):
    """Apply the two lid shell counts on the unsliced plate, before slicing."""
    lid = json.loads((PROFILE / "Lid_57_Thick.json").read_text())
    key = "Metadata/model_settings.config"
    with ZipFile(source) as src, ZipFile(dest, "w", ZIP_DEFLATED) as dst:
        config = ET.fromstring(src.read(key))
        obj, = [o for o in config.findall("object")
                if o.find("./metadata[@key='name']").get("value") == PARTS["lid"]]
        for prop in ("bottom_shell_layers", "top_shell_layers"):
            obj.insert(2, ET.Element("metadata", key=prop, value=lid[prop]))
        for f in src.namelist():
            dst.writestr(f, ET.tostring(config, encoding="utf-8", xml_declaration=True)
                         if f == key else src.read(f))


def slice_project(key, name, layout, meshes, temp, output):
    print("Bambu Studio", name, flush=True)
    job = temp / key
    job.mkdir()
    raw = job / (name + ".3mf")
    make_plate(raw, layout, meshes)
    settings = PROFILE / ("Lid_57_Thick.json" if key == "lid" else "Kit.json")
    if key in ("base", "clip"):
        data = json.loads(settings.read_text())
        data["print_sequence"] = "by layer"
        settings = job / "single.json"
        settings.write_text(json.dumps(data))
    command = [STUDIO, "--datadir", temp / "config", "--debug", "2", "--outputdir", job,
               "--orient", "0", "--arrange", "0"]
    profiles = ["--load-settings", f"{PROFILE / 'machine.json'};{settings}",
                "--load-filaments", PROFILE / "filament.json"]
    if key == "kit":
        run(command + profiles + ["--export-3mf", "unsliced.3mf", raw], job)
        raw = job / "with_lid_settings.3mf"
        lid_settings(job / "unsliced.3mf", raw)
        profiles = []  # Use the saved presets and the lid's per-object shell counts.
    filename = "A1_PLA_" + name + ".3mf"
    run(command + profiles + ["--slice", "0", "--export-3mf", filename, raw], job)
    with ZipFile(job / filename) as z:
        gcode = z.read("Metadata/plate_1.gcode").decode()
        print("\n".join(l for l in gcode.splitlines()[:16] if "estimated time" in l
                        or "weight [g]" in l or "object max height" in l), flush=True)
    shutil.move(job / filename, output / "3mf" / filename)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE.parents[2] / "tmp" / "s3_backpack_rebuilt",
                        help="New directory for models and print files")
    parser.add_argument("--stl-only", action="store_true", help="Skip Bambu Studio and export the three STLs and fit plate")
    args = parser.parse_args()
    dest = args.output.resolve()
    if dest.exists():
        parser.error(f"{dest} already exists. Use --output with a new directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".build-", dir=dest.parent) as folder:
        temp = Path(folder)
        (temp / "config").mkdir()
        output = temp / "products"
        (output / "3mf").mkdir(parents=True)
        meshes = render(temp, output)
        make_plate(output / "3mf" / "Optional_Fit.3mf", GAUGES, meshes)
        if not args.stl_only:
            slice_project("kit", "Full_57", KIT, meshes, temp, output)
            for key, name in [("lid", PARTS["lid"]), ("base", "Base_57"), ("clip", "Clip")]:
                slice_project(key, name, [(key, 128, 128)], meshes, temp, output)
        output.rename(dest)
    print("Saved", dest)


if __name__ == "__main__":
    main()

