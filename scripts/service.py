#!/usr/bin/python3
import json, os, re, sys, subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'core'))
from trust import endpoint_check
from browser_discovery import ORIGIN_PATTERN
from preferences import private, directory
from python_gateway import acknowledged_server_class
import socketio
acknowledged_server_class(socketio.AsyncServer)
config=directory(); private(config); path=config/'service.json'; private(path)
data=json.loads(path.read_text()); endpoint=data.get('endpoint') or ''; origin=data['origin']
if endpoint: endpoint=endpoint_check(endpoint)
if not re.fullmatch(ORIGIN_PATTERN,origin): raise SystemExit('Invalid Firefox origin')
trust=config/'trust.json'
os.environ.update(ASSISTANT_ORIGIN=origin,ASSISTANT_ENDPOINT=endpoint,ASSISTANT_MODE='delivery',ASSISTANT_STATE=str(Path(os.environ.get('XDG_STATE_HOME',Path.home()/'.local/state'))/'synology-image-assistant'))
if trust.exists(): os.environ['ASSISTANT_TRUST_FILE']=str(trust)
else: os.environ.pop('ASSISTANT_TRUST_FILE',None)
# Actual direct requests enforce endpoint-bound TLS policy; startup does not require an online NAS.
from diagnostics import record_restart
record_restart('backend')
os.execv('/bin/bash',['bash',str(root/'scripts/run.sh')])
