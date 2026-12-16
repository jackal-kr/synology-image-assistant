#!/usr/bin/python3
"""Configure a standard installed package; no legacy runtime dependency."""
import argparse, json, os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'core'))
from browser_discovery import origins, ORIGIN_PATTERN
from trust import endpoint_check
from preferences import directory, private
NAME='synology-image-assistant'; UNIT=NAME+'.service'; HOST='com.synology.extension.host'; EXT='synofoto-extension@synology.com'
CONFIG=Path(os.environ.get('XDG_CONFIG_HOME',Path.home()/'.config'))
AUTOSTART=CONFIG/'autostart'/f'{NAME}.desktop'
MANIFEST=Path.home()/'.mozilla/native-messaging-hosts'/f'{HOST}.json'
MANIFESTS=list(dict.fromkeys([MANIFEST, CONFIG/'mozilla/native-messaging-hosts'/f'{HOST}.json']))
def atomic(p, data):
    p.parent.mkdir(parents=True,exist_ok=True)
    if p.is_symlink(): raise ValueError('Refusing symlink: '+str(p))
    fd,tmp=tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd,'w') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally: Path(tmp).unlink(missing_ok=True)
def startup(enabled):
    if enabled: atomic(AUTOSTART,'[Desktop Entry]\nType=Application\nName=Synology Image Assistant\nExec=synology-image-assistant\nTerminal=false\nX-GNOME-Autostart-enabled=true\n')
    else: AUTOSTART.unlink(missing_ok=True)
def main():
    p=argparse.ArgumentParser(); p.add_argument('--endpoint'); p.add_argument('--origin'); p.add_argument('--fingerprint'); p.add_argument('--autostart',action='store_true'); p.add_argument('--remove',action='store_true'); p.add_argument('--icon',type=Path); a=p.parse_args()
    if os.getuid()==0: p.error('Run as desktop user, not root')
    conf=directory(); target=conf/'service.json'; native=str(ROOT/'native-host/discovery.py')
    if a.remove:
        from lifecycle import stop_for_exit
        stop_for_exit(Path(os.environ.get('XDG_STATE_HOME',Path.home()/'.local/state'))/NAME)
        subprocess.run(['systemctl','--user','stop',NAME+'-tray.service'],check=True)
        for manifest in MANIFESTS:
            if manifest.exists() and json.loads(manifest.read_text()).get('path')==native: manifest.unlink()
        startup(False); print('Integration removed; private configuration retained.'); return
    conf.mkdir(mode=0o700,parents=True,exist_ok=True); private(conf)
    if target.exists(): private(target); old=json.loads(target.read_text())
    else: old={}
    found=origins(); origin=a.origin or old.get('origin') or (found[0] if len(found)==1 else None)
    if not origin or not re.fullmatch(ORIGIN_PATTERN,origin): p.error('Install official Firefox extension and specify --origin moz-extension://UUID if detection is ambiguous')
    endpoint=a.endpoint if a.endpoint is not None else (old.get('endpoint') or '')
    if endpoint: endpoint=endpoint_check(endpoint)
    if a.fingerprint and not endpoint: p.error('Certificate fingerprint requires a NAS endpoint')
    for manifest in MANIFESTS:
        if manifest.is_symlink(): p.error('Refusing native host symlink')
        if not manifest.exists(): continue
        raw=json.loads(manifest.read_text())
        if raw.get('name')!=HOST or raw.get('allowed_extensions')!=[EXT]: p.error('Conflicting native host; inspect before replacing')
        if raw.get('path')!=native: p.error('Old native host still registered; remove old installation first')
    active=subprocess.run(['systemctl','--user','is-active','--quiet',UNIT]).returncode==0
    changed=old.get('origin')!=origin or (old.get('endpoint') or '')!=endpoint or bool(a.fingerprint)
    if not active and subprocess.check_output(['ss','-Hltn','sport = :18766'],text=True).strip(): p.error('Port 18766 already occupied')
    cmd=['/usr/bin/python3',str(ROOT/'core/trust.py')]; trust=conf/'trust.json'
    if a.fingerprint: subprocess.run(cmd+['approve',endpoint,'--file',str(trust),'--fingerprint',a.fingerprint],check=True)
    if endpoint and (a.endpoint is not None or a.fingerprint): subprocess.run(cmd+['check',endpoint,'--file',str(trust)],check=True)
    if active and changed:
        from lifecycle import stop_for_exit
        stop_for_exit(Path(os.environ.get('XDG_STATE_HOME',Path.home()/'.local/state'))/NAME)
    if a.icon:
        from PIL import Image
        with Image.open(a.icon) as image:
            image.thumbnail((256,256)); image.convert('RGBA').save(conf/'icon.png')
        os.chmod(conf/'icon.png',0o600)
        icons=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/'icons/hicolor/256x256/apps'
        icons.mkdir(parents=True,exist_ok=True)
        import shutil
        shutil.copyfile(conf/'icon.png',icons/'io.github.jackal_kr.SynologyImageAssistant.png')
    atomic(target,json.dumps({'origin':origin,'endpoint':endpoint}))
    for manifest in MANIFESTS: atomic(manifest,json.dumps({'name':HOST,'description':'Synology Image Assistant','path':native,'type':'stdio','allowed_extensions':[EXT]}))
    startup(a.autostart or AUTOSTART.exists())
    subprocess.run(['systemctl','--user','daemon-reload'],check=True)
    subprocess.run(['systemctl','--user','reset-failed',UNIT],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    subprocess.run(['systemctl','--user','start',UNIT],check=True)
    print('Configured. Run synology-image-assistant from your application menu.')
if __name__=='__main__':
    try: main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e: raise SystemExit('Setup failed: '+str(e))
