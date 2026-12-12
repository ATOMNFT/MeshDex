<div align="center">

# MeshDex

**Discover. Preview. Print.**

A local-first 3D model library for Windows.

![Platform](https://img.shields.io/badge/platform-Windows-2563eb?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-3776ab?style=flat-square)
![Format](https://img.shields.io/badge/format-STL-818cf8?style=flat-square)
![License](https://img.shields.io/github/license/ATOMNFT/MeshDex?style=flat-square)

[Getting started](#getting-started) · [Features](#features) · [Roadmap](#roadmap) · [Issues](https://github.com/ATOMNFT/MeshDex/issues)

</div>

---

## Overview

MeshDex brings scattered STL files together in one searchable library without moving or modifying the original models. Index folders across your PC, external drives and accessible network locations, inspect models in an interactive 3D viewport, and launch your preferred slicer directly.

## Features

| Library | 3D viewer |
| :--- | :--- |
| Multiple saved scan locations | Interactive rotation, zoom and pan |
| Recursive STL discovery | Solid and wireframe modes |
| Background scanning and cancellation | Model dimensions and triangle counts |
| Filename and path search | Vertex counts and camera reset |
| Persistent local SQLite index | Open in Slicer and Windows Explorer |

## Getting started

The initial v0.1.0 source build was tested by the project owner on Windows. The branded MeshDex source and packaged executable are being prepared; no downloadable executable is published yet.

Once the source files are present, install 64-bit Python 3.12 with the Python launcher, clone the repository, and run:

```powershell
git clone https://github.com/ATOMNFT/MeshDex.git
cd MeshDex
git switch dev
.\run.bat
```

The launcher installs dependencies into a local virtual environment.

### Using MeshDex

1. Add one or more non-overlapping folders or drives.
2. Select **Scan all locations** to discover STL files.
3. Search the library and select a model to preview.
4. Configure your slicer executable in **Slicer settings**.
5. Select **Open in Slicer** to launch the original file.

Slicer support depends on whether the installed executable accepts a model path as a positional argument.

## Privacy and file safety

All indexing and rendering are local. MeshDex does not move, rename or delete your models. Removing a scan location removes its index entries only. No cloud account is required.

## Development

Built with Python, PySide6, VTK and SQLite.

| Branch | Purpose |
| :--- | :--- |
| `main` | Reviewed, stable releases |
| `dev` | Ongoing development and testing |

Changes are reviewed through pull requests from development to main. Keep the dev branch after merging.

## Roadmap

| Version | Focus |
| :--- | :--- |
| v0.1.0 | STL indexing, viewer and slicer integration |
| v0.2.0 | Thumbnails, grid view, favorites and tags |
| v0.3.0 | Duplicate detection and folder monitoring |
| v0.4.0 | Mesh analysis and print history |
| v0.5.0 | Additional 3D formats |

Future features are planned, not currently implemented.

## Known limitations

STL files do not encode measurement units; dimensions are displayed in file units. Large meshes or libraries may slow the UI. Network scans depend on operating-system I/O. Windows graphics and packaged executable compatibility require testing.

## License

See [LICENSE](LICENSE).

---

<div align="center">

Developed by <a href="https://github.com/ATOMNFT">ATOMNFT</a>.

</div>
