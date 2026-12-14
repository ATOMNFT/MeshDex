# Known limitations

- STL does not specify units. MeshDex does not repair malformed files.
- Thumbnail renderer supports standard ASCII and binary STL, with a 100 MiB input limit and 500,000 triangle limit. Valid larger models may still open in the interactive viewer.
- CPU depth sorting is approximate; intersecting or concave faces may show artifacts.
- Cached thumbnails retain the same dark background across appearance themes to avoid regenerating images.
- Windows native title-bar colors depend on OS configuration. Application controls, cards and viewer background follow the selected theme.
- Cache size reports encoded image bytes, not physical SQLite file allocation. No automatic disk-size cap.
- Changes with unchanged file size and modification time are not detected; rescan after editing files. No folder watcher.
- One MeshDex instance is recommended, especially during cache maintenance. Parent-liveness checks occur between worker jobs; a long-running render may not stop immediately after an abnormal parent exit.
- Large interactive models or network filesystem access can temporarily slow the UI. The original list table loads all matching metadata rows.
- Removing a model from the index also removes its associated favorites, tag assignments and history.
- Historical scan access errors before Phase 4 cannot be reconstructed.
- The Windows executable is unsigned; Windows or antivirus may show warnings. No claim of antivirus certification.
