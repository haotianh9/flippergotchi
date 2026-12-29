# Attribution and license

The two derived snap interfaces and the adapted enclosure retain the supplied **Creative Commons Attribution–NonCommercial–ShareAlike (BY-NC-SA)** terms. The source metadata did not specify a license version. Retain the applicable terms and credits on the original model pages when sharing. These third-party and derived CAD/STL/3MF assets remain governed by their respective licenses below and are not covered by FlipperGotchi's root `LicenseRef-MITNC-1.0` (`LICENSE` Section 0).

- [ESP32-S3-DevKitC · Pins and No Pins Case](https://makerworld.com/en/models/551019) by **BDizzle**. The supplied case metadata identifies BY-NC-SA.
- [ESP32-S3-DevKitC · Basic Case](https://makerworld.com/models/159341) by **MisterBeaver**, credited in the supplied remix. The supplied metadata identifies BY-NC-SA.

The supplied FlipperGotchi case prototype contained the matching base and lid. Only their local snap rail and the matching negative socket profile are retained in `cad/openscad/snap_rail.stl` and `cad/openscad/snap_socket.stl`. The adaptation uses a new enclosure, PCB supports, wire exits, coax routing, SMA opening, USB relief, M3 fasteners, clip, gauges, and vented cover. The cover grows outward to `3.2 mm` while retaining its internal clearance. The original complete models are not bundled.

[Chrismettal's Flipper Zero Backpacks](https://github.com/Chrismettal/flipper-zero-backpacks) (CC BY-SA 4.0) informed the concept and connector arrangement. No geometry from that project is included.

[Flipper Devices' 3D models](https://github.com/flipperdevices/flipperzero-3d-models) ([GPL-3.0 repository license](https://github.com/flipperdevices/flipperzero-3d-models/blob/master/LICENSE)) provided the device reference for dimensional checks and assembly illustrations. The printable parts do not contain the device mesh. The board, sleeve, wires, and accessories in the illustrations represent nominal mechanical envelopes.

Printer, process, and filament presets in `build/profiles/` originate from the BBL profiles in Bambu Studio `02.08.02.61` with project-specific overrides for the A1, Generic PLA, and Textured PEI Plate.

The optional reconstruction workflow in `build/rebuild.py` uses [openscad-wasm](https://www.npmjs.com/package/openscad-wasm) (`0.0.4`, `GPL-2.0`) via npm inside a temporary directory and does not bundle it in this repository. Original Python build and clearance-check scripts (`build/rebuild.py`, `build/check_fit.py`) and repository documentation carry FlipperGotchi's root `LicenseRef-MITNC-1.0` where applicable; see [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).
