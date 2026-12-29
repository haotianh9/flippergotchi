#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Nominal 57 mm hardware and routing envelopes for clearance checks, in mm."""
from math import cos, pi
from pathlib import Path
import sys

DEFAULT_STL_DIR = Path(__file__).resolve().parent.parent / "print" / "stl"

try:
    import numpy as np
    import trimesh as t
    from scipy.interpolate import CubicSpline
except ImportError as _exc:
    np = None  # type: ignore[assignment]
    t = None  # type: ignore[assignment]
    CubicSpline = None  # type: ignore[assignment]
    _IMPORT_ERROR: ImportError | None = _exc
else:
    _IMPORT_ERROR = None


def _require_deps():
    if _IMPORT_ERROR is not None:
        raise SystemExit(
            f"Missing optional geometry dependency ({_IMPORT_ERROR}). "
            f"Install with: python -m pip install -r {Path(__file__).resolve().parent / 'requirements-fit.txt'}"
        )


def box(point, size):
    return t.creation.box(size).apply_translation(point)


def cyl(center, r, h, axis=2, ns=48):
    m = t.creation.cylinder(r, h, sections=ns)
    if axis != 2:
        m.apply_transform(t.transformations.rotation_matrix(np.pi / 2, np.eye(3)[1 - axis]))
    return m.apply_translation(center)


def curve(points, n=36):
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    return CubicSpline(s, np.array(points), axis=0, bc_type='natural')(np.linspace(0, s[-1], n))


def bolts():
    for i in [-1, 1]:
        yield ('M3 shank', cyl((i * 7, 0, 1.4), 1.5, 8), '879093')
        yield ('M3 button', cyl((i * 7, 0, -3.45), 2.95, 1.7), '74828a')
        nut = cyl((i * 7, 0, 3.2), 2.75 / cos(pi / 6), 2.4, 2, 6)
        yield ('M3 nut', nut, 'aab1b5')


def board(n):
    yield ('PCB', box([0, 0, 23.8], [28, n, 1.6]), '18272c')
    for s in [-1, 1]:
        x = s * 12.7
        yield ('Plastic headers', box([x, 0, 21.73], [2.54, 55.88, 2.54]), 'd8982b')
        for j in np.arange(22) - 10.5:
            y = j * 2.54
            yield ('Pins', box([x, y, 19.8], [0.64, 0.64, 10.8]), 'dea140')
            yield ('Solder', cyl([x, y, 25.15], 0.81, 1.1, ns=12), 'babcc0')
        yield ('USB', box([s * 5.45, -n / 2 + 3.1, 26.2], [9.3, 7.8, 3.2]), 'cad0d2')
        yield ('USB insert', box([s * 5.45, -n / 2 - 0.84, 26.2], [8.4, 0.15, 2.55]), '22272a')
        yield ('USB tab', box([s * 5.45, -n / 2 - 0.93, 26.2], [6.4, 0.1, 0.56]), '969797')
    yield ('Module', box([0, n / 2 - 6.2, 25.05], [18, 25, 0.9]), '1f282e')
    yield ('Shield', box([-1.9, n / 2 - 10, 26.65], [13.2, 16.9, 2.3]), 'b5bfc2')
    yield ('RF base', box([6.7, n / 2 - 1.6, 26.2], [3, 3, 1.4]), 'ebe4d2')
    yield ('RF plug', cyl([6.7, n / 2 - 1.6, 27.7], 1.26, 1.8), 'daa441')
    yield ('LED', box([-5.1, -10, 25.55], [5, 5, 1.9]), 'efefdf')
    yield ('LED die', cyl([-5.1, -10, 26.55], 1.9, 0.15), 'fbd580')
    for y in [0, 5.25]:
        yield ('Switch', box([5.4, y, 25.25], [5, 3.2, 1.3]), 'c1c6c8')
        yield ('Cap', cyl([5.4, y, 26.35], 1.13, 1.2), '444949')
    for j in [-1, 0, 1]:
        yield ('Indicators', box([3.8 + j * 2.45, -5, 25.2], [1.5, 2.4, 1.2]), 'd4e8e7')
    yield ('Regulator', box([-5.1, 2.5, 25.5], [4.5, 6.6, 1.8]), '303336')
    yield ('Serial', box([4, -14, 25.4], [5, 5, 1.6]), '444849')
    for j in range(5):
        for i in [-1, 1]:
            yield ('Small contacts', box([4 + i * 2.65, -16 + j, 25.1], [1, 0.52, 1]), 'd6d7cd')
    for j in range(6):
        yield ('Small contacts', box([-6.5 + j * 2.6, n / 2 - 18.7, 25], [1.15, 1.8, 0.8]), 'cabb8a')
    for i in range(22):
        for s in [-1, 1]:
            yield ('Masks', box([s * 10.8, (i - 10.5) * 2.54, 24.64], [1.2, 0.52, 0.08]), 'e3dfd8')


def duPont(n):
    for i in [-1, 1]:
        for j in [0, 1]:
            x, y = (12.7 * i, i * ((10 if i < 0 else 9.5) - j + (0.5 if i < 0 else 0)) * 2.54)
            yield ('DuPont 16.5 drop', box([x, y, 13.48], [2.5, 2.5, 13.96]), '282d33')


def antenna(n):
    b = n / 2 + 0.5

    def part(name, y0, y1, r, color='d09a3e', ns=48):
        return (name, cyl([-2.2, b + (y0 + y1) / 2, 11.2], r, y1 - y0, 1, ns), color)
    yield part('SMA hex', -2.7, 0, 5.2, ns=6)
    yield part('SMA barrel', -9, -2.7, 2.62)
    yield part('SMA thread', 0, 10, 3.18)
    yield part('SMA washer', 2.2, 2.9, 5.4)
    yield part('SMA nut', 2.9, 5.1, 4.9, ns=6)
    yield part('Antenna collar', 6.2, 14.4, 4.95, '292e34')
    for i in range(6):
        yield part('Grip', 6.2 + i * 0.9, 6.6 + i * 0.9, 5.1, '3b4247')
    yield part('Elbow', 14.15, 21, 4.05, '252e37')
    yield ('Swivel', cyl([-2.2, b + 21, 11.2], 4.05, 7.5, 0), '252e37')
    yield ('Hinge', cyl([-2.2, b + 21, 11.2], 1.75, 7.7, 0), '586368')
    start = np.array([-2.2, b + 21, 11.2])
    end = start + [0, 47, 51]
    for k, q, w in [(0, 0.18, 4.12), (0.18, 0.22, 4.24), (0.22, 0.96, 3.72), (0.96, 1, 3.42)]:
        yield ('Rod', t.creation.cylinder(radius=w, segment=(start + (end - start) * k, start + (end - start) * q), sections=48), '2d373e')


def coax(n):
    b = n / 2 + 0.5
    return curve([[-2.2, b - 8, 11.2], [-2.2, b - 15, 11.2], [-1.8, b - 22, 11.3], [0, b - 28, 11.8], [5, b - 30, 12.5], [9, b - 26, 13.1], [11.3, b - 17, 13.4], [9.0, b - 6.4, 14], [8.7, b + 1, 14], [11.0, b + 8.7, 15.2], [12.35, b + 12.6, 20.2], [11, b + 11, 26.5], [7.8, b + 6, 28.6], [6.7, b - 2.1, 28.3]], 96)


def wires(n):
    for i in [-1, 1]:
        for j in [0, 1]:
            x, y = (12.7 * i, i * ((10 if i < 0 else 9.5) - j + (0.5 if i < 0 else 0)) * 2.54)
            points = [[x, y, 6.6], [x, y, 6.1]]
            if i == 1:
                points += [[x, y - 1.6, 4.35], [x + 0.48, y - 3.1, 4.12], [x + 2.25, y - 3.9, 4.16], [x + 5, y - 3.9, 4.42]]
            else:
                points += [[x + 1.9, y, 4.35], [-8, y, 4.15], [-1, y + 1.2, 4.12], [6, y + 1.9, 4.13], [11, y + 3.68, 4.15], [17.7, y + 3.68, 4.71]]
            out = curve(points, 48)
            yield (i, j, out)


def models(folder=None):
    _require_deps()
    if folder is None:
        folder = DEFAULT_STL_DIR
    c = t.load(folder / "01_Clip.stl")
    # In the base coordinate frame the clip spans -X, Z maps to Y,
    # and its 5 mm mounting pad touches the underside at base Z = 0.
    c.apply_transform([[-1, 0, 0, 0], [0, 0, 1, -5.8], [0, 1, 0, -5], [0, 0, 0, 1]])
    b = t.load(folder / "02_Base_57.stl")
    l = t.load(folder / "Lid_57_Thick.stl")
    height = 23.4 + l.extents[2]
    l.apply_transform(np.diag([-1,1,-1,1])).apply_translation([0,0,height])
    return c, b, l


def check(folder):
    """Check nominal mechanical clearances. Values reflect these design dimensions only."""
    from collections import defaultdict
    c, b, lid = models(folder=folder)
    parts = {"clip":c, "base":b, "lid":lid}
    for name, m in parts.items():
        print(f"{name}: XYZ in assembly {m.extents.round(3)} mm, {m.volume/1000:.3f} cm³")
        if not m.is_volume or m.body_count != 1 or (m.area_faces == 0).any():
            raise ValueError(f"{name}: check watertightness and triangle areas")

    def overlap(a, b):
        return abs(t.boolean.intersection([a,b], engine="manifold").volume)

    for x,y in (("clip","base"), ("base","lid"), ("clip","lid")):
        print(f"Overlap {x} / {y}: {overlap(parts[x],parts[y]):.6f} mm³")
    hardware = defaultdict(list)
    for name, solid, _ in [*bolts(), *board(57), *duPont(57), *antenna(57)]:
        hardware[name].append(solid)
    for i in (-1, 1):
        hardware[f"USB plug {i}"].append(box([i*5.45,-35.4,26.2],[12.6,12,8.0]))
    worst = 0
    for name, solids in hardware.items():
        feature = t.util.concatenate(solids)
        for key, part in parts.items():
            shared = overlap(feature,part)
            worst = max(worst, shared)
            if shared > .0001:
                print(f"Check clearance {name} / {key}: {shared:.6f} mm³")
    print(f"Largest hardware / print overlap: {worst:.6f} mm³")
    cable = coax(57)
    print(f"Example coax centreline length: {np.linalg.norm(np.diff(cable,axis=0),axis=1).sum():.1f} mm")
    for key, obj in (("base",b),("lid",lid)):
        distance = t.proximity.closest_point(obj,cable)[1].min()
        print(f"Coax centreline to {key}: {distance:.3f} mm")
    d = min(t.proximity.closest_point(b,line)[1].min() for _,_,line in wires(57))
    print(f"Wire centrelines to base: {d:.3f} mm")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "folder",
        nargs="?",
        type=Path,
        help="directory with the three STL files (default: hardware/s3_backpack/print/stl)",
    )
    args = parser.parse_args()
    check(args.folder)

