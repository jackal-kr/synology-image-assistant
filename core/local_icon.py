"""Import only artwork from the locally installed official extension."""
import configparser, json, os, zipfile, tempfile, io
from pathlib import Path
from browser_discovery import profile_roots, EXTENSION
from preferences import directory, private
from PIL import Image
APP='io.github.jackal_kr.SynologyImageAssistant'
def import_icon():
    conf=directory(); conf.mkdir(mode=0o700,parents=True,exist_ok=True); private(conf)
    if (conf/'icon.png').exists(): private(conf/'icon.png'); return False
    for root in profile_roots():
        profiles=configparser.ConfigParser(interpolation=None)
        try: profiles.read(root/'profiles.ini')
        except (OSError,ValueError,configparser.Error): continue
        for section in profiles.sections():
            if not section.startswith('Profile'): continue
            try:
                profile=Path(profiles[section]['Path']); profile=root/profile if profiles[section].getboolean('IsRelative',fallback=True) else profile
                with zipfile.ZipFile(profile/'extensions'/ (EXTENSION+'.xpi')) as z:
                    def read(name,limit):
                        if z.getinfo(name).file_size>limit: raise ValueError('Oversize icon')
                        return z.read(name)
                    manifest=json.loads(read('manifest.json',65536)); ident=manifest.get('browser_specific_settings',manifest.get('applications',{})).get('gecko',{}).get('id')
                    if ident!=EXTENSION: continue
                    raw=read('assets/images/extension_128.png',65536)
                with Image.open(io.BytesIO(raw)) as im:
                    if im.size!=(128,128): continue
                    image=im.convert('RGBA')
                icons=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/'icons/hicolor/128x128/apps'; icons.mkdir(parents=True,exist_ok=True)
                for dest in (conf/'icon.png',icons/(APP+'.png')):
                    fd,tmp=tempfile.mkstemp(dir=dest.parent)
                    try:
                        with os.fdopen(fd,'wb') as f: image.save(f,format='PNG')
                        os.replace(tmp,dest)
                    finally: Path(tmp).unlink(missing_ok=True)
                return True
            except (OSError,ValueError,KeyError,zipfile.BadZipFile,configparser.Error): continue
    return False
