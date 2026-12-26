# Contributing to FlipperGotchi

The project is preparing its first public alpha. Read [first release](docs/first_public_release.md), [project structure](PROJECT_STRUCTURE.md), [architecture](docs/flippergotchi_architecture.md) and [validation matrix](docs/flippergotchi_validation_matrix.md). Prioritize reliable, reproducible passive measurements and authorized standard low-power laboratory communication.

## Bug reports

Include exact release/commit, FAP target/API, board and ESP32 profile, host OS, expected/actual behavior, minimal reproducible steps with controlled sources, and sanitized counters or synthetic examples. Distinguish hardware observations from simulation. Never attach credentials, raw third-party frames or IQ, private identifiers, paths or unreviewed capture bundles. Report security issues through [SECURITY.md](SECURITY.md).

## Changes and tests

Use one focused change per PR. Explain problem, affected component, tests, failure modes, compatibility and evidence. Reuse shared tools and canonical documents. Run offline tests before hardware tests. Flash only with explicit operator approval and a recovery path.

```sh
python tools/check_doc_links.py
python tools/check_reward_parity.py
python tools/check_no_secrets.py
python tools/verify_evidence_manifest.py tests/fixtures/minimal_run/run_info.json
python -m unittest discover -s tests -p 'test_*.py' -v
```

See the [hardware guide](docs/current_hardware_development_guide.md) for development builds and [evidence policy](docs/evidence_policy.md) for provenance and retention of negative results. Compilation and simulation alone do not prove hardware acceptance.

## Scope and rights

The first public release supports lawful passive observation and qualified normal low-power Wi-Fi/BLE communication with owned or controlled sources. New TX services must satisfy the [low-power TX contract](docs/low_power_radio_tx.md), with explicit bounded authorization, independent power and stop evidence. Experimental advanced RF research is separate from public capability admission. Do not add intrusive actions, credential-oriented capture, public-network cellular interaction or arbitrary waveform transmission to the public distribution. Contributions must be yours to submit, identify third-party material and its license, and comply with the repository's [license](LICENSE). Final contribution terms and upstream redistribution obligations require review before publication.
