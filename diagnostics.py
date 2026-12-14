"""Latest scan access issues and current thumbnail failures, stored locally."""
import time

def migrate(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS scan_issues(
            root TEXT NOT NULL, path TEXT NOT NULL, reason TEXT NOT NULL,
            seen_at REAL NOT NULL, PRIMARY KEY(root,path)
        );
        CREATE TRIGGER IF NOT EXISTS scan_issue_location_deleted AFTER DELETE ON locations
        BEGIN DELETE FROM scan_issues WHERE root=OLD.path; END;
    """)

def replace_scan_issues(db,root,issues,complete=True):
    # On cancellation retain previous diagnostics and add newly observed issues.
    if complete:
        db.execute('DELETE FROM scan_issues WHERE root=?',(root,))
    db.executemany("""INSERT OR REPLACE INTO scan_issues(root,path,reason,seen_at)
        VALUES(?,?,?,?)""",((root,str(path),str(reason)[:2000],time.time()) for path,reason in issues))

def list_issues(db,render_version):
    scan=[('Scan access',p,r,reason,'Rescan') for p,r,reason in db.execute(
        'SELECT path,root,reason FROM scan_issues ORDER BY path')]
    thumbs=[('Thumbnail rejected' if s=='error' else 'Thumbnail retry',p,r,e or 'No reason recorded',
             'Manual retry' if s=='error' else 'Automatic retry / rescan')
        for p,r,s,e in db.execute("""SELECT m.path,m.root,t.status,t.error FROM thumbnails t
        JOIN models m ON m.path=t.path AND m.size=t.size AND m.mtime=t.mtime
        WHERE t.render_version=? AND t.status IN ('error','retry') ORDER BY m.path""",(render_version,))]
    return scan+thumbs
