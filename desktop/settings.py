#!/usr/bin/python3
import os, sys, subprocess, threading, re
from datetime import datetime
from pathlib import Path
import gi
gi.require_version('Gtk','4.0'); gi.require_version('Adw','1')
from gi.repository import Gtk, Adw, Gio, GLib
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'core')); sys.path.insert(0,str(ROOT/'scripts'))
from capabilities import probe
from setup import startup, AUTOSTART
import json
from ui_language import tr, LANGUAGES, selected, save_language
APP='io.github.jackal_kr.SynologyImageAssistant'
ICON='io.github.jackal_kr.SynologyImageAssistant.Community'
class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP,flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.initial_about=False
        self.add_main_option('about',0,GLib.OptionFlags.NONE,GLib.OptionArg.NONE,'Show About',None)
    def do_handle_local_options(self,options):
        if options.contains('about'):
            self.initial_about=True
            self.register(None)
            if self.get_is_remote():
                self.activate_action('about',None)
                return 0
        return -1
    def do_startup(self):
        Adw.Application.do_startup(self)
        # Start background services without delaying the GNOME activation.
        try: subprocess.Popen(['systemctl','--user','start','--no-block','synology-image-assistant-tray.service'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL)
        except OSError: pass
        self.tray_seen=False
        def appeared(*_): self.tray_seen=True
        def vanished(*_):
            if self.tray_seen: self.quit()
        self.watch=Gio.bus_watch_name(Gio.BusType.SESSION,'org.kde.StatusNotifierItem.ImageAssistant',Gio.BusNameWatcherFlags.NONE,appeared,vanished)
        for name,callback in [('settings',self.settings),('about',self.about),('help',self.help),('exit',self.exit)]:
            a=Gio.SimpleAction.new(name,None); a.connect('activate',lambda a,p,cb=callback:cb()); self.add_action(a)
    def help(self):
        Gio.AppInfo.launch_default_for_uri('https://kb.synology.com/en-global/DSM/tutorial/Frequently_asked_questions_about_Synology_Image_Assistant',None)
    def exit(self):
        # Tray owns the single shutdown sequence, even without a visible tray watcher.
        try:
            bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
            bus.call_sync('org.kde.StatusNotifierItem.ImageAssistant','/StatusNotifierItem','org.kde.StatusNotifierItem','QuitIndicator',None,None,Gio.DBusCallFlags.NONE,2000,None)
            self.quit()
        except GLib.Error: self.message(self.window,tr('Unable to exit'))
    def do_activate(self):
        if self.initial_about:
            self.initial_about=False
            self.about()
        else:
            self.settings()
    def about(self):
        # Adw.Dialog needs a parent; tray About opens Settings if necessary.
        if not getattr(self,'window',None): self.settings()
        d=Adw.AboutDialog(application_name='Synology Image Assistant',application_icon=ICON,version=(ROOT/'VERSION').read_text().strip(),developer_name='JOD',website='https://github.com/jackal-kr/synology-image-assistant',comments=tr('Unofficial companion for the official Synology browser extension.'),license_type=Gtk.License.GPL_3_0,developers=['JOD'])
        d.present(self.window)
    def settings(self):
        if getattr(self,'window',None): self.window.present(); return
        w=Adw.ApplicationWindow(application=self,title='Synology Image Assistant',default_width=440,resizable=False); self.window=w
        w.connect('close-request',self.closed)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL); w.set_content(box); header=Adw.HeaderBar(); box.append(header)
        menu=Gio.Menu()
        for label,action in [('About','about'),('Help','help')]: menu.append(tr(label),'app.'+action)
        exit_section=Gio.Menu(); exit_section.append(tr('Exit'),'app.exit'); menu.append_section(None,exit_section)
        header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic',menu_model=menu,tooltip_text=tr('Application menu')))
        stack=Gtk.Stack(hhomogeneous=True,vhomogeneous=True); switch=Gtk.StackSwitcher(stack=stack,halign=Gtk.Align.CENTER,margin_top=10,margin_bottom=10); box.append(switch); box.append(stack)
        def content():
            page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8,margin_start=12,margin_end=12,margin_bottom=12)
            group=Adw.PreferencesGroup(); page.append(group)
            return page,group
        general,group=content()
        keys=list(LANGUAGES); row=Adw.ComboRow(title=tr('Language'),model=Gtk.StringList.new([tr(LANGUAGES[k]) for k in keys]),selected=keys.index(selected())); group.add(row)
        def language_changed(r,*_):
            try: save_language(keys[r.get_selected()])
            except (OSError,ValueError): self.message(w,tr('Could not save language')); return
            self.hold()
            try: w.close(); self.settings()
            finally: self.release()
        row.connect('notify::selected',language_changed)
        auto=Adw.SwitchRow(title=tr('Start at login'),active=AUTOSTART.exists()); group.add(auto)
        def toggle(r,*_):
            try: startup(r.get_active())
            except (OSError,ValueError):
                r.handler_block(toggle_id)
                r.set_active(AUTOSTART.exists())
                r.handler_unblock(toggle_id)
                self.message(w,tr('Could not change startup setting'))
        toggle_id=auto.connect('notify::active',toggle)
        export=Adw.ActionRow(title=tr('Export debug logs'),activatable=True); group.add(export); export.connect('activated',lambda *_: self.export(w))
        clear=Adw.ActionRow(title=tr('Clear debug logs'),activatable=True); group.add(clear); clear.connect('activated',lambda *_: self.clear_logs(w))
        stack.add_titled(general,'general',tr('General'))
        page,codecs=content(); self.rows={}; self.checking=False
        for name in ('HEIF / HEIC','HEVC','VP9','MPEG-2','H.264 / AVC','AV1','VC-1'):
            r=Adw.ActionRow(title=name); codecs.add(r)
            status=Gtk.Label(label=tr('Checking…'),valign=Gtk.Align.CENTER); status.add_css_class('dim-label'); r.add_suffix(status); self.rows[name]=status
        footer=Gtk.Box(spacing=8); self.checked_at=Gtk.Label(label=tr('Checking codecs…'),xalign=0,hexpand=True); self.checked_at.add_css_class('dim-label'); footer.append(self.checked_at)
        self.refresh_button=Gtk.Button(label=tr('Check again')); self.refresh_button.connect('clicked',lambda *_:self.check()); footer.append(self.refresh_button); page.append(footer)
        stack.add_titled(page,'codecs',tr('Codecs'))
        # Both tabs share the compact natural height of the larger page.
        self.check(); w.present()
    def closed(self,*_): self.window=None; return False
    def check(self):
        if self.checking: return
        self.checking=True; self.refresh_button.set_sensitive(False)
        rows=self.rows.copy(); checked_at=self.checked_at; button=self.refresh_button
        def work():
            dec=set(re.findall(r'^\s*V[.A-Z]{5}\s+(\w+)\s',probe(['ffmpeg','-hide_banner','-decoders']),re.M)); enc=probe(['ffmpeg','-hide_banner','-encoders']); heif=probe(['heif-convert','--list-decoders']); vals={'HEIF / HEIC':bool(re.search(r'libde265|HEVC|H\.265',heif,re.I)),'HEVC':'hevc' in dec,'VP9':'vp9' in dec,'MPEG-2':'mpeg2video' in dec,'H.264 / AVC':'h264' in dec and 'libx264' in enc,'AV1':'av1' in dec,'VC-1':'vc1' in dec}
            def apply():
                for name,row in rows.items():
                    row.set_label(tr('✓ Available') if vals[name] else tr('Not detected'))
                    row.remove_css_class('dim-label'); row.remove_css_class('success'); row.remove_css_class('warning'); row.add_css_class('success' if vals[name] else 'warning')
                checked_at.set_label(tr('Checked {time}',time=datetime.now().strftime('%H:%M:%S'))); button.set_sensitive(True)
                if self.rows is not None and self.checked_at is checked_at: self.checking=False
                return False
            GLib.idle_add(apply)
        threading.Thread(target=work,daemon=True).start()
    def message(self,w,msg):
        d=Adw.AlertDialog(heading=msg); d.add_response('ok',tr('OK')); d.set_close_response('ok'); d.present(w)
    def clear_logs(self,w):
        d=Adw.AlertDialog(heading=tr('Clear debug logs?'),body=tr('All retained diagnostic events will be deleted. New events will continue to be recorded.'))
        d.add_response('cancel',tr('Cancel')); d.add_response('clear',tr('Clear'))
        d.set_response_appearance('clear',Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response('cancel'); d.set_close_response('cancel')
        def response(dialog,result):
            if result!='clear': return
            try:
                from diagnostics import clear_logs
                clear_logs()
            except (OSError,ValueError): self.message(w,tr('Could not clear debug logs'))
            else: self.message(w,tr('Debug logs cleared'))
        d.connect('response',response); d.present(w)
    def export(self,w):
        # Asynchronous native chooser; cancel is not an export failure.
        dialog=Gtk.FileDialog(title=tr('Export debug information'),accept_label=tr('Save'),initial_name='image-assistant-debug.txt')
        codecs='\n'.join(k+': '+v.get_label() for k,v in self.rows.items())
        def response(d,result,*_):
            try:
                file=d.save_finish(result)
            except GLib.Error as exc:
                if not (exc.matches(Gtk.dialog_error_quark(),Gtk.DialogError.DISMISSED) or exc.matches(Gio.io_error_quark(),Gio.IOErrorEnum.CANCELLED)):
                    self.message(w,tr('Export failed'))
                return
            try:
                path=file.get_path()
                if path is None: raise ValueError('Local report path required')
                import urllib.request,json
                try:
                    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:18766/health',timeout=2) as res: health=json.load(res)
                    health={k:health.get(k) for k in ('service','build','gateway','mode','active_requests','last_capability_ms')}
                except Exception: health={'service':'unavailable'}
                from diagnostics import export_text, write_report
                write_report(path,'Synology Image Assistant '+(ROOT/'VERSION').read_text().strip()+'\n'+json.dumps(health,indent=2)+'\n'+codecs+'\n\nDiagnostic events (UTC; private IP addresses may be present):\n'+export_text())
            except Exception: self.message(w,tr('Export failed'))
        dialog.save(w,None,response)
if __name__=='__main__':
    raise SystemExit(App().run(sys.argv))
