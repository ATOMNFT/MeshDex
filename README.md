<div align="center">

<img src="assets/logo.webp" alt="MeshDex" width="660">

**Discover. Preview. Print.**

A local-first 3D model library for Windows.

![Version](https://img.shields.io/badge/version-0.1.0-168be8?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows-2563eb?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-3776ab?style=flat-square)
![Build](https://github.com/ATOMNFT/MeshDex/actions/workflows/windows-build.yml/badge.svg?branch=dev)
![License](https://img.shields.io/github/license/ATOMNFT/MeshDex?style=flat-square)

[Features](#features) · [Getting started](#getting-started) · [Roadmap](#roadmap)

</div>

## Preview

![MeshDex showing an indexed STL library and interactive model preview](assets/screenshot.webp)

## Features

| Library | 3D viewer |
| --- | --- |
| Multiple saved scan locations | Rotate, pan and zoom |
| Recursive STL indexing | Solid and wireframe modes |
| Background scanning and cancellation | Reset camera view |
| Filename and path search | Dimensions and mesh counts |
| Persistent SQLite index | Malformed STL error handling |
| Show in Explorer | Open in Slicer |

MeshDex indexes files in place. It does not move, rename or delete original models.

## Getting started

Install 64-bit Python 3.12 with the Python launcher, then run:

```powershell
git clone -b dev https://github.com/ATOMNFT/MeshDex.git
cd MeshDex
.\run.bat
```

Add folders, scan your library, select a model and configure your preferred slicer executable. The slicer must accept a model path as a command-line argument.

To build a standalone Windows distribution, run `build.bat`. Keep the entire `dist/MeshDex` directory together. Automated build artifacts are available from successful [Windows build runs](https://github.com/ATOMNFT/MeshDex/actions/workflows/windows-build.yml).

## Development

Built with Python, PySide6, VTK and SQLite. `main` is for stable releases; `dev` is the permanent development branch. Changes are reviewed via pull requests before release.

## Known limitations

STL files do not specify measurement units. Large models may slow the UI. Network scans depend on filesystem availability. Malformed models are rejected, not repaired. The packaged Windows executable requires runtime validation. Existing settings and database identifiers retain the legacy STLVault name for compatibility.

## Roadmap

| Version | Planned focus |
| --- | --- |
| v0.1.0 | STL library, viewer and slicer integration |
| v0.2.0 | Thumbnails, grid view, favorites and tags |
| v0.3.0 | Duplicate detection and folder monitoring |
| v0.4.0 | Mesh analysis and print history |
| v0.5.0 | Additional model formats |

## License

See [LICENSE](LICENSE).

---
<div align="center">Developed by <a href="https://github.com/ATOMNFT">ATOMNFT</a>.</div>
