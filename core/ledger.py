# SPDX-License-Identifier: GPL-3.0-or-later
"""Versioned delivery ledger and read-only presentation model."""
import sqlite3
import time
from datetime import datetime, timedelta
from contextlib import closing
from pathlib import Path

def migrate(db):
    version=db.execute('PRAGMA user_version').fetchone()[0]
    if version>3: raise ValueError('Unsupported ledger version')
    db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, unit INTEGER, source_bytes INTEGER, status TEXT, output_bytes INTEGER DEFAULT 0, encoder TEXT, updated REAL, transaction_hash TEXT)')
    columns={r[1] for r in db.execute('PRAGMA table_info(jobs)')}
    for name,kind in [('endpoint','TEXT'),('filename','TEXT'),('created','REAL'),('conversion_seconds','REAL'),('delivery_seconds','REAL'),('failure_code','INTEGER'),('upload_bytes','INTEGER'),('upload_rate','REAL'),('conversion_percent','REAL'),('conversion_speed','REAL'),('conversion_elapsed','REAL'),('conversion_eta','REAL')]:
        if name not in columns: db.execute(f'ALTER TABLE jobs ADD COLUMN {name} {kind}')
    db.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, job_id TEXT NOT NULL, status TEXT NOT NULL, at REAL NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS previews (seq INTEGER PRIMARY KEY, format TEXT NOT NULL, filename TEXT, source_bytes INTEGER, seconds REAL, at REAL NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS preview_failures (seq INTEGER PRIMARY KEY, filename TEXT, reason TEXT NOT NULL, at REAL NOT NULL)')
    # Additive privacy columns; older RC6 can still open this ledger.
    for table in ('jobs', 'previews'):
        if 'history_hidden' not in {r[1] for r in db.execute(f'PRAGMA table_info({table})')}:
            db.execute(f'ALTER TABLE {table} ADD COLUMN history_hidden INTEGER NOT NULL DEFAULT 0')
    db.execute('CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status)')
    db.execute('CREATE INDEX IF NOT EXISTS jobs_updated ON jobs(updated)')
    db.execute('CREATE INDEX IF NOT EXISTS previews_at ON previews(at)')
    db.execute('CREATE INDEX IF NOT EXISTS events_at ON events(at)')
    db.execute('CREATE INDEX IF NOT EXISTS preview_failures_at ON preview_failures(at)')
    db.execute('CREATE TABLE IF NOT EXISTS preview_archive (format TEXT PRIMARY KEY, total INTEGER NOT NULL, reset_at REAL NOT NULL, since_reset INTEGER NOT NULL)')
    db.execute('PRAGMA user_version=3')

def prune_history(db, now=None):
    """Compact history in the caller's transaction; retain delivery identities.

    Preview archive preserves aggregate lifetime counts and the current reset epoch.
    Called at backend startup, when no workers are writing.
    """
    now=time.time() if now is None else now
    db.execute("DELETE FROM events WHERE at<? AND job_id IN (SELECT id FROM jobs WHERE status IN ('confirmed','conversion_failed','cancelled'))",(now-30*86400,))
    db.execute('DELETE FROM preview_failures WHERE at<?',(now-90*86400,))
    reset=0
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='statistics_settings'").fetchone():
        row=db.execute('SELECT reset_at FROM statistics_settings WHERE id=1').fetchone()
        if row: reset=row[0]
    cutoff=now-90*86400
    # The INSERT/UPDATE and DELETE must commit together, never count twice.
    db.execute('''INSERT INTO preview_archive(format,total,reset_at,since_reset)
        SELECT format,COUNT(*),?,SUM(at>=?) FROM previews WHERE at<? GROUP BY format
        ON CONFLICT(format) DO UPDATE SET
          total=preview_archive.total+excluded.total,
          since_reset=CASE WHEN preview_archive.reset_at=excluded.reset_at
            THEN preview_archive.since_reset ELSE 0 END+excluded.since_reset,
          reset_at=excluded.reset_at''',(reset,reset,cutoff))
    db.execute('DELETE FROM previews WHERE at<?',(cutoff,))


def status_counts(path):
    """Lightweight tray read: never fetch media history or statistics."""
    path=Path(path)
    if not path.exists(): return {'counts':{}}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        return {'counts':dict(db.execute('SELECT status,COUNT(*) FROM jobs GROUP BY status'))}


def snapshot(path):
    path=Path(path)
    if not path.exists(): return {'jobs':[], 'pending_jobs':[], 'counts':{}, 'events':[], 'previews':[], 'preview_counts':{}, 'periods':{}}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN') # One consistent snapshot of jobs, history and counters.
        cols={r[1] for r in db.execute('PRAGMA table_info(jobs)')}
        allowed=['id','unit','source_bytes','status','output_bytes','encoder','updated','filename','created','conversion_seconds','delivery_seconds','failure_code','upload_bytes','upload_rate','conversion_percent','conversion_speed','conversion_elapsed','conversion_eta']
        select='SELECT '+','.join(c for c in allowed if c in cols)+' FROM jobs'
        visible=' WHERE history_hidden=0' if 'history_hidden' in cols else ''
        jobs=[dict(r) for r in db.execute(select+visible+' ORDER BY updated DESC LIMIT 500')]
        pending_jobs=[dict(r) for r in db.execute(select+" WHERE status IN ('converting','uploading','waiting','uncertain','missing') ORDER BY updated DESC")]
        counts=dict(db.execute('SELECT status,COUNT(*) FROM jobs GROUP BY status'))
        events=[]
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
            events=[dict(r) for r in db.execute('SELECT job_id,status,at FROM events ORDER BY seq DESC LIMIT 200')]
        previews=[]; preview_counts={}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='previews'").fetchone():
            preview_cols={r[1] for r in db.execute('PRAGMA table_info(previews)')}
            visible=' WHERE history_hidden=0' if 'history_hidden' in preview_cols else ''
            previews=[dict(r) for r in db.execute('SELECT * FROM previews'+visible+' ORDER BY seq DESC LIMIT 500')]
            preview_counts=dict(db.execute('SELECT format,COUNT(*) FROM previews GROUP BY format'))
        failures=[]
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='preview_failures'").fetchone():
            failures=[dict(r) for r in db.execute("SELECT * FROM preview_failures ORDER BY seq DESC LIMIT 500")]
        periods={}
        reset=0
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='statistics_settings'").fetchone():
            row=db.execute('SELECT reset_at FROM statistics_settings WHERE id=1').fetchone(); reset=row[0] if row else 0
        now=datetime.now(); today=now.replace(hour=0,minute=0,second=0,microsecond=0)
        labels=('Today','Last 7 days','Lifetime')
        starts=tuple(max(x,reset) for x in (today.timestamp(),(today-timedelta(days=6)).timestamp(),0))
        period_counts=[{} for _ in labels]
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='previews'").fetchone():
            for fmt,*totals in db.execute('SELECT format,SUM(at>=?),SUM(at>=?),SUM(at>=?) FROM previews WHERE at>=? GROUP BY format',(*starts,min(starts))):
                for period_group,total in zip(period_counts,totals):
                    if total: period_group[fmt]=total
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='preview_archive'").fetchone():
            for fmt,total,epoch,since in db.execute('SELECT format,total,reset_at,since_reset FROM preview_archive'):
                preview_counts[fmt]=preview_counts.get(fmt,0)+total
                if epoch==reset and since:
                    period_counts[2][fmt]=period_counts[2].get(fmt,0)+since
        # Show untracked files without allowing automatic deletion or replay.
        orphans=[]
        for p in path.parent.glob('*.mp4'):
            if p.is_symlink() or not p.is_file(): continue
            if not db.execute('SELECT 1 FROM jobs WHERE id=?',(p.stem,)).fetchone():
                try: orphans.append({'filename':p.name,'bytes':p.stat().st_size})
                except FileNotFoundError: pass
        delivered=db.execute("SELECT COUNT(CASE WHEN updated>=? THEN 1 END),COUNT(CASE WHEN updated>=? THEN 1 END),COUNT(CASE WHEN updated>=? THEN 1 END) FROM jobs WHERE status='confirmed'",starts).fetchone()
        for label,pp,total in zip(labels,period_counts,delivered):
            periods[label]={'previews':pp,'delivered':total}

    return {'jobs':jobs,'pending_jobs':pending_jobs,'counts':counts,'events':events,'previews':previews,'preview_counts':preview_counts,'periods':periods,'statistics_reset_at':reset,'failures':failures,'orphans':orphans}

def media_name(meta):
    # Only explicit filename metadata, never temporary transfer tokens.
    for key in ('fileName','filename','originalFileName','name'):
        value=meta.get(key)
        if isinstance(value,str) and 0<len(value)<=255 and not any(ord(c)<32 or ord(c)==127 or c in '/\\' for c in value):
            return value
    return None

def record_preview(path,fmt,name,size,seconds):
    if fmt not in ('JPEG','HEIF','VIDEO','PNG','TIFF','WEBP','BMP','GIF'): fmt='OTHER'
    with closing(sqlite3.connect(path,timeout=10)) as db, db:
        db.execute('INSERT INTO previews(format,filename,source_bytes,seconds,at) VALUES(?,?,?,?,?)',(fmt,name,size,seconds,time.time()))


def record_failure(path,name,reason):
    from failure_reasons import safe_reason
    with closing(sqlite3.connect(path,timeout=10)) as db, db:
        db.execute('INSERT INTO preview_failures(filename,reason,at) VALUES(?,?,?)',(name,safe_reason(reason),time.time()))


def clear_completed_history(path):
    """Hide completed history and remove its filenames without changing counts.

    All delivery identities and unresolved jobs remain intact. This is not a
    secure erase of SQLite WAL pages, backups, logs or independent inventories.
    """
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('UPDATE previews SET history_hidden=1, filename=NULL, source_bytes=NULL')
        db.execute('DELETE FROM preview_failures')
        db.execute("UPDATE jobs SET history_hidden=1, filename=NULL WHERE status IN ('confirmed','conversion_failed','cancelled')")
        db.execute("DELETE FROM events WHERE job_id IN (SELECT id FROM jobs WHERE history_hidden=1)")
