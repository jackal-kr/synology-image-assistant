# SPDX-License-Identifier: GPL-3.0-or-later
"""Serialize local lifecycle commands; pause admission before stopping."""
import fcntl, os, subprocess, time
from pathlib import Path
from control import request
UNIT='synology-image-assistant.service'
def command(root,action,timeout=1350):
    if action not in ('start','stop','restart','pause','resume','enable','disable','exit'): raise ValueError('Unknown action')
    root=Path(root); root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.is_symlink() or root.stat().st_uid!=os.getuid() or root.stat().st_mode&0o077: raise ValueError('Unsafe state directory')
    fd=os.open(root/'lifecycle.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise ValueError('Another service command is running')
        if action in ('pause','resume'): return request(root,action)
        if action=='exit':
            result=subprocess.run(['systemctl','--user','show',UNIT,'--property=ActiveState','--value'],check=True,capture_output=True,text=True,timeout=10)
            state=result.stdout.strip()
            if state=='inactive': return {'success':True}
            if state=='failed':
                # No healthy core to drain. Stop/reset the failed unit, not an active unit.
                subprocess.run(['systemctl','--user','stop',UNIT],check=True,capture_output=True,text=True,timeout=30)
                return {'success':True}
            if state!='active': raise ValueError('Service is transitioning; retry exit')
            action='stop'
        if action in ('stop','restart'):
            # Never stop if admission cannot be closed or work cannot drain.
            request(root,'pause'); deadline=time.monotonic()+timeout
            while request(root,'status')['active']:
                if time.monotonic()>=deadline: raise TimeoutError('Drain timed out; service remains paused')
                time.sleep(.25)
        subprocess.run(['systemctl','--user',action,UNIT],check=True,capture_output=True,text=True,timeout=1260)
        return {'success':True}


def stop_for_exit(root):
    """Exit is also valid when the unit has stopped or failed."""
    return command(root,'exit')
