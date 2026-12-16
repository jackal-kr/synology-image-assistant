# SPDX-License-Identifier: GPL-3.0-or-later
"""Private same-user control channel; never exposed through the public gateway."""
import http.client, json, os, socket, stat, tempfile
from pathlib import Path

def publish(root, address):
    root=Path(root); fd,name=tempfile.mkstemp(prefix='.control-',dir=root)
    try:
        with os.fdopen(fd,'w') as f: json.dump({'socket':str(address)},f)
        os.replace(name,root/'control.json')
    finally: Path(name).unlink(missing_ok=True)

def request(root,action,key=None):
    if action not in ('discard','pause','resume','status','reset_statistics','clear_completed_history'): raise ValueError('Unknown control action')
    root=Path(root)
    def private(path,kind):
        st=path.lstat()
        if not kind(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077: raise ValueError('Unsafe local control endpoint')
    private(root,stat.S_ISDIR); pointer=root/'control.json'; private(pointer,stat.S_ISREG)
    address=Path(json.loads(pointer.read_text())['socket'])
    if not address.is_absolute(): raise ValueError('Invalid control endpoint')
    private(address.parent,stat.S_ISDIR); private(address,stat.S_ISSOCK)
    class UnixConnection(http.client.HTTPConnection):
        def connect(self):
            self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); self.sock.settimeout(self.timeout); self.sock.connect(str(address))
    connection=UnixConnection('localhost',timeout=5)
    try:
        connection.request('GET' if action=='status' else 'POST','/control/'+action,json.dumps({'id':key}) if action=='discard' else None,{'Content-Type':'application/json'})
        response=connection.getresponse(); result=json.loads(response.read(4096))
        if response.status!=200 or result.get('success') is not True: raise ValueError(result.get('reason','Control request failed'))
        return result
    finally: connection.close()


def discard(root,key): return request(root,'discard',key)
