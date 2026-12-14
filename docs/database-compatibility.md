# Database compatibility verification

The published v0.1.0 schema has two tables: locations and models. v0.2.0 retains both definitions, adds seven tables through idempotent migrations, and preserves the same data directory and QSettings identity.

Run the focused tests from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_database_compatibility.py -v
```

These use the actual app.connect() initialization with DB patched to a temporary on-disk SQLite file. They verify fresh initialization, direct v0.1.0 schema migration, reopened metadata and thumbnail persistence, unchanged-file rescan and modified-file invalidation, SQLite integrity and original STL bytes. No production database or QSettings values are changed. The legacy fixture recreates the released schema; it is not a copy of a user's historical database.

Windows UI testing with a genuine historical backup is optional additional coverage; do not overwrite the live database to test an upgrade. Existing user acceptance covered settings preservation and packaged runtime behavior. Downgrading a migrated database is not a supported recovery strategy: use a pre-upgrade backup instead.
