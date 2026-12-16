# SPDX-License-Identifier: GPL-3.0-or-later
"""Private atomic preferences; applied on next service start."""
import json, os, tempfile, time, sqlite3
from pathlib import Path
from contextlib import closing
DEFAULT={'encoder':'auto','preview_workers':2,'cache_gib':5}
def validate(data):
    if not isinstance(data,dict) or set(data)!=set(DEFAULT): raise ValueError('Invalid preferences fields')
    if data['encoder'] not in ('auto','cpu','vaapi'): raise ValueError('Invalid encoder')
    for key,lo,hi in [('preview_workers',1,4),('cache_gib',1,50)]:
        if type(data[key]) is not int or not lo<=data[key]<=hi: raise ValueError('Invalid '+key)
    return dict(data)
def directory(): return Path(os.environ.get('XDG_CONFIG_HOME',Path.home()/'.config'))/'synology-image-assistant'
def private(p):
    if p.is_symlink() or p.stat().st_uid!=os.getuid() or p.stat().st_mode&0o077: raise ValueError('Private configuration required')
def load(root=None):
    root=Path(root or directory()); p=root/'preferences.json'
    if not p.exists() and not p.is_symlink(): return dict(DEFAULT)
    private(root); private(p)
    if not p.is_file(): raise ValueError('Invalid preferences file')
    return validate(json.loads(p.read_text()))
def save(data,root=None):
    data=validate(data); root=Path(root or directory()); root.mkdir(mode=0o700,parents=True,exist_ok=True); private(root)
    fd,tmp=tempfile.mkstemp(dir=root,prefix='.preferences-')
    try:
        with os.fdopen(fd,'w') as f: json.dump(data,f); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,root/'preferences.json')
    finally: Path(tmp).unlink(missing_ok=True)
def reset_statistics(path):
    with closing(sqlite3.connect(path,timeout=10)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS statistics_settings (id INTEGER PRIMARY KEY CHECK(id=1), reset_at REAL NOT NULL)')
        db.execute('INSERT OR REPLACE INTO statistics_settings VALUES(1,?)',(time.time(),))
