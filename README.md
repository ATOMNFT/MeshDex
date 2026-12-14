<div align="center">

<img src="assets/logo.webp" alt="MeshDex" width="660">

**Discover. Preview. Print.**

A local-first STL model library for Windows.

![Version](https://img.shields.io/badge/version-0.2.0-168be8?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows-2563eb?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-3776ab?style=flat-square)
![Build](https://github.com/ATOMNFT/MeshDex/actions/workflows/windows-build.yml/badge.svg?branch=main)
![License](https://img.shields.io/github/license/ATOMNFT/MeshDex?style=flat-square)

[Download](https://github.com/ATOMNFT/MeshDex/releases/latest) · [Features](#features) · [Getting started](#getting-started) · [Changelog](CHANGELOG.md)

</div>

## Preview

### Original Blue

[![MeshDex v0.2.0 Original Blue theme with visual STL gallery and interactive viewer](assets/screenshot-blue.webp)](assets/screenshot-blue.webp)

### Additional themes

| Dark | Light |
| :---: | :---: |
| [![MeshDex Dark theme](assets/screenshot-dark.webp)](assets/screenshot-dark.webp) | [![MeshDex Light theme](assets/screenshot-light.webp)](assets/screenshot-light.webp) |

Switch between all three themes from the application toolbar. Click any screenshot to view it at full size.

## Features

| Library | Viewer and appearance |
| --- | --- |
| Multiple saved scan locations and background indexing | Interactive STL rotation, pan and zoom |
| Cached 256 × 256 WebP thumbnails and adjustable grid | Solid and wireframe rendering |
| Grid and list views, persistent preferences | Reset camera and mesh dimensions/counts |
| Favorites, multiple tags and recent history | Original Blue, Dark and Light themes |
| Filename, path and tag search | Open in Slicer and Show in Explorer |
| Sorting and size/location filters | Malformed STL preview handling |
| Library statistics and cache management | Scan access and thumbnail rejection diagnostics |

MeshDex indexes files in place. It does not move, rename or delete original models. Library metadata and thumbnail images are stored locally in SQLite.

## Getting started

Download the Windows x64 ZIP from [GitHub Releases](https://github.com/ATOMNFT/MeshDex/releases), extract the entire archive, and launch MeshDex.exe. Keep its accompanying files together. A SHA-256 checksum is published alongside the ZIP.

To run from source, install 64-bit Python 3.12 with the Python launcher:

```powershell
git clone https://github.com/ATOMNFT/MeshDex.git
cd MeshDex
.\run.bat
```

Add folders, scan your library, select a model and configure your slicer executable. Choose a theme from the top toolbar. The slicer must accept a model path as a command-line argument.

## Development

Use the permanent dev branch for development. Build the standalone Windows distribution with build.bat. Regression tests run with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Version tags on main trigger automated Windows ZIP and checksum publishing. See [Actions](https://github.com/ATOMNFT/MeshDex/actions) and [release preparation](docs/v0.2.0-phase5.md).

## Data and compatibility

Close MeshDex before backing up its local database in %LOCALAPPDATA%\STLVault. The legacy directory and QSettings identifiers are retained for compatibility. Original files remain read-only.

## Known limitations

See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Roadmap

| Version | Planned focus |
| --- | --- |
| v0.1.0 | STL library, viewer and slicer integration |
| v0.2.0 | Visual gallery, organization, diagnostics and themes |
| v0.3.0 | Duplicate detection and folder monitoring |
| v0.4.0 | Mesh analysis and print history |
| v0.5.0 | Additional model formats |

## License

See [LICENSE](LICENSE).
