# ASCP OS official devices

| Device | Codename | Maintainer |
| --- | --- | --- |
| Redmi Turbo 3 / POCO F6 | `peridot` | [kenway214](https://github.com/kenway214) |

## API

- `API/devices/<codename>.json` contains device and release information and references maintainers by GitHub handle.
- `API/team.json` contains maintainer details.
- `API/updater/<codename>.json` contains the PixelOS-compatible full OTA and optional paired incremental OTA.
- `API/updater/changelogs/<codename>.md` contains the current release changelog.
- `API/updater/canary/<codename>.json` and `API/updater/canary/changelogs/<codename>.md` contain Canary OTA metadata and changelogs. An empty Canary feed means no Canary package is published.
- `API/changelogs/<codename>.md` and `API/instructions/<codename>.md` contain release history and installation instructions.

The Updater reads `https://raw.githubusercontent.com/kenway214/official_devices/17.2/API/updater/<codename>.json` and downloads packages using the URLs in that feed.

## Release metadata

Set `ASCP_OTA_BASE_URL` in the device product makefile, for example:

```make
ASCP_MAINTAINER := kenway214
ASCP_OTA_BASE_URL := https://sourceforge.net/projects/project-peridot/files/release-builds/
ASCP_OTA_CANARY_BASE_URL := https://sourceforge.net/projects/project-peridot/files/test-builds/
```

Place these settings before inheriting the ASCP vendor configuration. Each device can set a different HTTPS directory. SourceForge browsing directories are converted automatically to direct download directories. `mka bacon` generates the full OTA feed; `mka bacon --delta` also includes a compatible incremental when available.

The build creates `<codename>.json` in the product output and updates the corresponding device and OTA records in this repository. Use `mka bacon --canary` or `mka bacon --canary --delta` to build for the Canary channel. The Canary ZIP, checksum, JSON and log are created in `out/target/product/<codename>/canary/`, and metadata is written to `API/updater/canary/<codename>.json`. Each channel uses its own incremental target-files backup. Upload the ZIP files and verify their download URLs before publishing the generated metadata. Update the device changelog for the release.

Validate all metadata with `python3 tools/validate_devices.py`. To compare a feed with an OTA artifact, run `python3 tools/ota_feed.py validate-ota API/updater/peridot.json --artifact /path/to/ASCP.zip`.
