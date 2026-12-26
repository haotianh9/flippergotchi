# Optional upstream development references

The nine peer Git submodules in this directory are a pinned, read-only research library. They are **not mandatory dependencies of the FlipperGotchi Unified S3 alpha**. Their purpose is to make source study, implementation comparison, provenance review and independent reference experiments reproducible.

See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md#verified-vendor-gitlinks-and-root-license-documents) for the canonical peer inventory of all nine upstream projects, exact commits, original licenses, technical roles and attribution. In particular, HeroesLament/newmodem (nrwave) is managed on equal terms with the original eight; it is not an imported Rust runtime or a claim of implemented 5G communication.

## Ordinary users

Use the matched release artifacts and [quickstart](../docs/quickstart.md) once the alpha is published. Do not initialize submodules just to install or operate FlipperGotchi.

## Developers

A plain clone is sufficient to obtain FlipperGotchi source; it does not fetch the contents of these submodules by default. Initialize only the reference checkout needed for a specific development task, or all nine when deliberately setting up the research workspace:

```sh
git submodule update --init -- vendor/newmodem
git submodule update --init --recursive vendor
git submodule status
```

The second command may fetch large repositories and their nested dependencies. It is optional. Do not run upstream examples or firmware just because their source was fetched. Preserve local changes before updating; never edit these read-only reference copies in place.

### Updating pins

Review an upstream change and its license before accepting a new reference revision. Fetch and check out the chosen commit within the relevant submodule, then commit the updated gitlink in the parent repository and update the exact pin in THIRD_PARTY_NOTICES.md and any affected reproducibility documentation. Do not automatically follow moving branch tips in a release build.

### Build boundary

The separate historical ESP-SDR build tools do use the pinned `vendor/esp-sdr` checkout. The separate legacy Marauder backend uses an ignored working fork, documented in [ESP32 dependencies](../firmware/esp32_firmware/DEPENDENCIES.md). These are not requirements for building the unified S3 application from its own sources and pinned ESP-IDF environment. The RC2 acceptance test must build and package the public pair with **all nine references uninitialized**. The existing development packager has a `--skip-espsdr` switch; verify clean-checkout operation and correct reference-versus-build provenance before claiming public packaging is independent.

Other projects linked in the [research roadmap](../docs/sdr_lte_integration_plan.md#813-upstream-project-roles-provenance-and-labreference-architecture-2026-12-23) remain link-only research references unless explicitly promoted. This is not a ranking of their importance.

A gitlink is not a license grant, an SBOM entry proving linkage, or an exemption from attribution. Preserve original notices for incorporated code and resolve derivative-work and distribution obligations separately. See the [release gates](../docs/first_public_release.md).
