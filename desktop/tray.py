#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""StatusNotifierItem and flat D-Bus menu, without GTK or Ayatana."""
import fcntl, json, os, signal, subprocess, sys, threading, time, urllib.request
from pathlib import Path
import gi
gi.require_version('GdkPixbuf','2.0')
from gi.repository import Gio, GLib, GLibUnix, GdkPixbuf
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'core'))
from ledger import status_counts
from control import request
from lifecycle import command as service_command
from presentation import connection_status
from ui_language import tr, current_language
from diagnostics import event as diagnostic, record_restart
from tray_registration import Registration, contains_item
UNIT = 'synology-image-assistant.service'
STATE = Path(os.environ.get('XDG_STATE_HOME', Path.home()/'.local/state'))/'synology-image-assistant'
SNI = 'org.kde.StatusNotifierItem'
MENU = 'com.canonical.dbusmenu'
ITEM_PATH = '/StatusNotifierItem'
MENU_PATH = '/MenuBar'
NAME = 'org.kde.StatusNotifierItem.ImageAssistant'
WATCHER = 'org.kde.StatusNotifierWatcher'
WATCHER_PATH = '/StatusNotifierWatcher'
V = GLib.Variant

def interface(name, props, methods, signals):
    xml = '<node><interface name="'+name+'">'
    for key, typ in props.items():
        xml += f'<property name="{key}" type="{typ}" access="read"/>'
    for key, ins, outs in methods:
        xml += f'<method name="{key}">' + ''.join(f'<arg type="{t}" direction="in"/>' for t in ins) + ''.join(f'<arg type="{t}" direction="out"/>' for t in outs) + '</method>'
    for key, args in signals:
        xml += f'<signal name="{key}">' + ''.join(f'<arg type="{t}"/>' for t in args) + '</signal>'
    return Gio.DBusNodeInfo.new_for_xml(xml+'</interface></node>')

class Tray:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.busy = self.polling = False
        self.stopping = False
        self.exit_code = 0
        self.name_owned = False
        self.watcher_owner = None
        self.registration_generation = 0
        self.registration_pending = False
        self.registration = Registration(diagnostic)
        self.initialized=threading.Event()
        self.activation = None
        self.revision = 1
        self.language=current_language()
        self.rows = {0: {'children-display': V('s','submenu')}}
        for i,label in [(1,'Settings'),(2,'About'),(3,'Help'),(5,'Exit')]:
            self.rows[i] = {'label': V('s',tr(label)),'enabled': V('b',True),'visible': V('b',True)}
        self.rows[4]={'type':V('s','separator')}
        self.props = {'Category':V('s','ApplicationStatus'),'Id':V('s','synology-image-assistant'),'Title':V('s','Synology Image Assistant'),'Status':V('s','Active'),'WindowId':V('i',0),'IconName':V('s','image-x-generic-symbolic'),'IconPixmap':V('a(iiay)',[]),'AttentionIconName':V('s','dialog-warning-symbolic'),'AttentionIconPixmap':V('a(iiay)',[]),'OverlayIconName':V('s',''),'OverlayIconPixmap':V('a(iiay)',[]),'IconThemePath':V('s',''),'ItemIsMenu':V('b',False),'Menu':V('o',MENU_PATH),'ToolTip':V('(sa(iiay)ss)',('',[],'Synology Image Assistant','Checking'))}
        icon=ROOT/'desktop/icons/synology-image-assistant-tray.svg'
        try:
            pix=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(icon),32,32,True).add_alpha(False,0,0,0)
            data=pix.get_pixels(); argb=bytearray()
            for y in range(pix.get_height()):
                for x in range(pix.get_width()):
                    off=y*pix.get_rowstride()+4*x; r,g,b,a=data[off:off+4]; argb.extend((a,r,g,b))
            self.props['IconName']=V('s',''); self.props['IconPixmap']=V('a(iiay)',[(pix.get_width(),pix.get_height(),bytes(argb))])
        except Exception: pass
        self.menu_props = {'Version':V('u',3),'TextDirection':V('s','ltr'),'Status':V('s','normal'),'IconThemePath':V('as',[])}
        self.sni_info = interface(SNI,{k:v.get_type_string() for k,v in self.props.items()},[(m,['i','i'],[]) for m in ('Activate','SecondaryActivate','ContextMenu')]+[('Scroll',['i','s'],[]),('ProvideXdgActivationToken',['s'],[]),('QuitIndicator',[],[])],[('NewIcon',[]),('NewToolTip',[]),('NewStatus',['s'])])
        self.menu_info = interface(MENU,{k:v.get_type_string() for k,v in self.menu_props.items()}, [('GetLayout',['i','i','as'],['u','(ia{sv}av)']),('GetGroupProperties',['ai','as'],['a(ia{sv})']),('GetProperty',['i','s'],['v']),('Event',['i','s','v','u'],[]),('EventGroup',['a(isvu)'],['ai']),('AboutToShow',['i'],['b']),('AboutToShowGroup',['ai'],['ai','ai'])],[('LayoutUpdated',['u','i']),('ItemsPropertiesUpdated',['a(ia{sv})','a(ias)'])])
        self.bus.register_object(ITEM_PATH,self.sni_info.interfaces[0],self.call,self.prop,None)
        self.bus.register_object(MENU_PATH,self.menu_info.interfaces[0],self.call,self.prop,None)
        self.owner = Gio.bus_own_name_on_connection(self.bus, NAME, Gio.BusNameOwnerFlags.NONE, self.acquired, self.lost)
        self.watch = Gio.bus_watch_name_on_connection(self.bus,WATCHER,Gio.BusNameWatcherFlags.NONE,self.watcher_up,self.watcher_down)
        self.item_watch = self.bus.signal_subscribe(WATCHER,WATCHER,'StatusNotifierItemUnregistered',WATCHER_PATH,None,Gio.DBusSignalFlags.NONE,self.item_unregistered,None)
    def acquired(self,*args):
        self.name_owned = True
        self.verify_registration()
    def lost(self,*args):
        self.name_owned = False
        if not self.stopping:
            diagnostic('tray_failed',reason='dbus_name_lost')
            # Keep the explicit Exit worker alive until it has drained the core.
            if self.busy: return
            self.exit_code = 1
        self.stop()
    def item_unregistered(self,connection,sender,path,iface,signal_name,parameters,data):
        if sender == self.watcher_owner and contains_item(parameters.unpack(),NAME,self.bus.get_unique_name(),ITEM_PATH):
            self.verify_registration()
    def watcher_up(self,connection,name,owner):
        self.registration_generation += 1
        self.registration_pending = False
        self.watcher_owner = owner
        self.verify_registration()
    def watcher_down(self,*args):
        self.registration_generation += 1
        self.registration_pending = False
        self.watcher_owner = None
        if not self.stopping and not self.busy:
            self.registration.missing()
    def verification_tick(self):
        if self.name_owned and self.watcher_owner is None and not self.stopping and not self.busy:
            self.registration.missing(); self.registration.failed()
        self.verify_registration()
        return not self.stopping
    def current_registration(self,generation):
        return (generation == self.registration_generation and self.name_owned
                and self.watcher_owner is not None and not self.stopping and not self.busy)
    def verify_registration(self,after_register=False):
        if self.registration_pending or not self.current_registration(self.registration_generation):
            return
        self.registration_pending = True
        generation = self.registration_generation
        self.bus.call(self.watcher_owner,WATCHER_PATH,'org.freedesktop.DBus.Properties','Get',
                      V('(ss)',(WATCHER,'RegisteredStatusNotifierItems')),GLib.VariantType.new('(v)'),
                      Gio.DBusCallFlags.NONE,3000,None,self.verified,(generation,after_register))
    def verified(self,bus,result,context):
        generation,after_register = context
        try:
            items = bus.call_finish(result).unpack()[0]
        except GLib.Error:
            if generation == self.registration_generation:
                self.registration_pending = False
                if self.current_registration(generation):
                    self.registration.missing(); self.registration.failed()
            return
        if generation != self.registration_generation: return
        self.registration_pending = False
        if not self.current_registration(generation): return
        if contains_item(items,NAME,self.bus.get_unique_name(),ITEM_PATH):
            self.registration.confirmed()
        elif after_register:
            self.registration.missing(); self.registration.failed()
        else:
            self.registration.missing(); self.register(generation)
    def register(self,generation):
        self.registration_pending = True
        self.bus.call(self.watcher_owner,WATCHER_PATH,WATCHER,'RegisterStatusNotifierItem',
                      V('(s)',(NAME,)),None,Gio.DBusCallFlags.NONE,3000,None,self.registered,generation)
    def registered(self,bus,result,generation):
        try: bus.call_finish(result)
        except GLib.Error:
            if generation == self.registration_generation:
                self.registration_pending = False
                if self.current_registration(generation):
                    self.registration.missing(); self.registration.failed()
            return
        if generation != self.registration_generation: return
        self.registration_pending = False
        self.verify_registration(after_register=True)
    def prop(self,conn,sender,path,iface,key): return (self.props if iface==SNI else self.menu_props).get(key)
    def selected(self,i,keys): return {k:v for k,v in self.rows[i].items() if not keys or k in keys}
    def layout(self,i,depth,keys):
        children = [V('(ia{sv}av)',self.layout(j,0,keys)) for j in sorted(self.rows) if j] if i==0 and depth!=0 else []
        return (i,self.selected(i,keys),children)
    def call(self,conn,sender,path,iface,method,params,inv):
        try:
            a=params.unpack(); out=None
            if iface==SNI:
                if method=='ProvideXdgActivationToken':
                    token=a[0]
                    self.activation=(sender, token, time.monotonic()) if token and len(token)<=8192 else None
                elif method=='QuitIndicator': self.action(5)
                elif method in ('Activate','SecondaryActivate'): self.notify_status()
            elif method=='GetLayout': out=V('(u(ia{sv}av))',(self.revision,self.layout(*a)))
            elif method=='GetGroupProperties': out=V('(a(ia{sv}))', ([(i,self.selected(i,a[1])) for i in a[0] if i in self.rows],))
            elif method=='GetProperty': out=V('(v)',(self.rows[a[0]][a[1]],))
            elif method=='Event':
                if a[1]=='clicked': self.action(a[0],sender=sender)
            elif method=='EventGroup':
                for i,event,*_ in a[0]:
                    if event=='clicked': self.action(i,sender=sender)
                out=V('(ai)',([],))
            elif method=='AboutToShow': out=V('(b)',(False,))
            elif method=='AboutToShowGroup': out=V('(aiai)',([],[]))
            inv.return_value(out)
        except Exception as e: inv.return_dbus_error('com.canonical.dbusmenu.Error.Failed',str(e))
    def take_activation_token(self,sender):
        pending=self.activation
        self.activation=None
        if pending and pending[0]==sender and time.monotonic()-pending[2]<5:
            return pending[1]
        return None
    def notify(self,title,message):
        self.bus.call('org.freedesktop.Notifications','/org/freedesktop/Notifications','org.freedesktop.Notifications','Notify',V('(susssasa{sv}i)',('Synology Image Assistant',0,'io.github.jackal_kr.SynologyImageAssistant.Community',title,message,[],{},5000)),None,Gio.DBusCallFlags.NONE,3000,None,None,None)
        return False
    def notify_status(self):
        self.notify('Synology Image Assistant',tr('Stopping assistant…') if self.busy else tr(getattr(self,'status','Checking service')))
    def action(self,i,sender=None):
        token=self.take_activation_token(sender)
        if self.busy: return
        if i in (1,2):
            env=os.environ.copy(); env.pop('XDG_ACTIVATION_TOKEN',None); env.pop('DESKTOP_STARTUP_ID',None)
            if token: env['XDG_ACTIVATION_TOKEN']=token
            subprocess.Popen([sys.executable,str(ROOT/'desktop/settings.py')]+(['--about'] if i==2 else []),env=env)
        elif i==3:
            Gio.AppInfo.launch_default_for_uri('https://kb.synology.com/en-global/DSM/tutorial/Frequently_asked_questions_about_Synology_Image_Assistant',None)
        elif i==5 and not self.busy:
            self.busy=True
            diagnostic('shutdown_requested')
            self.rows[5]['enabled']=V('b',False)
            self.rows[5]['label']=V('s',tr('Stopping assistant…'))
            self.update_menu()
            self.notify(tr('Stopping assistant…'),tr('Finishing active tasks before stopping.'))
            def work():
                try:
                    self.initialized.wait()
                    service_command(STATE,'exit')
                except Exception: GLib.idle_add(self.exit_failed)
                else: GLib.idle_add(self.exit_done)
            threading.Thread(target=work,daemon=True).start()
    def update_menu(self):
        self.revision+=1; self.bus.emit_signal(None,MENU_PATH,MENU,'LayoutUpdated',V('(ui)',(self.revision,0)))
    def exit_done(self):
        diagnostic('shutdown_finished',success=True)
        try: self.notify(tr('Assistant stopped'),tr('All background services have stopped.'))
        finally: self.stop()
        return False
    def exit_failed(self):
        diagnostic('shutdown_finished',success=False,reason='shutdown_failed')
        if not self.name_owned:
            self.exit_code=1
            return self.stop()
        self.busy=False; self.rows[5]['enabled']=V('b',True); self.rows[5]['label']=V('s',tr('Exit')); self.update_menu()
        self.notify(tr('Unable to exit'),tr('Service did not finish safely. Retry Exit or check debug logs.')); return False
    def refresh(self):
        if self.polling: return True
        self.polling=True
        def work():
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:18766/health',timeout=1) as r: health=json.load(r)
                if health.get('service')!='image-assistant': health={}
            except Exception: health={}
            GLib.idle_add(self.render,health)
        threading.Thread(target=work,daemon=True).start(); return True
    def render(self,health):
        self.polling=False
        lang=current_language()
        if lang!=self.language:
            self.language=lang
            for i,label in [(1,'Settings'),(2,'About'),(3,'Help'),(5,'Stopping assistant…' if self.busy else 'Exit')]: self.rows[i]['label']=V('s',tr(label))
            self.update_menu()
        self.status=connection_status(health)
        if not (Path(os.environ.get('XDG_CONFIG_HOME',Path.home()/'.config'))/'synology-image-assistant/service.json').is_file():
            self.status='Waiting for Firefox extension — restart assistant after installing extension'
        elif not health:
            self.status='Service unavailable — restart assistant'
        if self.status=='Synology recently connected': self.status='Installed, connected and ready'
        from request_trust import read_private
        try: warning=read_private(STATE/'security-warning.json',{})
        except (OSError,ValueError): warning={}
        if warning and time.time()-warning.get('at',0)<30:
            if time.monotonic()-getattr(self,'last_security_warning',-1000)>90:
                self.last_security_warning=time.monotonic()
                self.notify(tr('NAS delivery blocked'),tr(warning.get('message','Security check failed')))
        if health.get('mode')=='preview': self.status=tr(self.status)+tr(' — previews only')
        tip=V('(sa(iiay)ss)',('',[],'Synology Image Assistant',tr('Stopping assistant…') if self.busy else tr(self.status)))
        if not tip.equal(self.props['ToolTip']):
            self.props['ToolTip']=tip; self.bus.emit_signal(None,ITEM_PATH,SNI,'NewToolTip',None)
        return False
    def run(self):
        diagnostic('tray_started')
        self.refresh(); GLib.timeout_add_seconds(3,self.refresh)
        GLib.timeout_add_seconds(15,self.verification_tick)
        for sig in (signal.SIGINT,signal.SIGTERM): GLibUnix.signal_add(GLib.PRIORITY_DEFAULT,sig,self.stop)
        threading.Thread(target=record_restart,args=('tray',),daemon=True).start()
        try:
            if not self.stopping: self.loop.run()
        except Exception:
            self.exit_code=1
            diagnostic('tray_failed',reason='unexpected_tray_exit')
            raise
        finally: diagnostic('tray_stopped',success=self.exit_code==0)
        return self.exit_code
    def stop(self):
        self.stopping=True
        self.loop.quit()
        return False

if __name__=='__main__':
    lock=Path(os.environ['XDG_RUNTIME_DIR'])/'synology-image-assistant-tray.lock'
    fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: sys.exit(0)
    try: tray=Tray()
    except Exception:
        diagnostic('tray_failed',reason='startup_failed')
        raise
    conf=Path(os.environ.get('XDG_CONFIG_HOME',Path.home()/'.config'))/'synology-image-assistant/service.json'
    def initialize():
        try:
            result=subprocess.run([sys.executable,str(ROOT/'scripts/setup.py')],capture_output=True,timeout=45)
            if result.returncode: GLib.idle_add(tray.notify,'Synology Image Assistant',tr('Automatic setup incomplete. Install or enable the Firefox extension and restart the assistant.'))
        except (OSError,subprocess.SubprocessError):
            GLib.idle_add(tray.notify,'Synology Image Assistant',tr('Automatic setup failed. Restart the assistant or check service logs.'))
    def initialize_and_signal():
        try: initialize()
        finally: tray.initialized.set()
    threading.Thread(target=initialize_and_signal,daemon=True).start()
    raise SystemExit(tray.run())
