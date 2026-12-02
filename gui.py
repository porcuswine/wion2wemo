"""Native desktop front end for the checked WiOn converter."""
import argparse
import contextlib
import datetime
import os
from pathlib import Path
import queue
import threading
import uuid
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from gui_backend import Session, check_preflash_retry
from auto_setup import find_factory, AutomaticSetup
import wion_flash as w
from plug_name import names
from saved_wifi import WindowsStore, CredentialError
from udp_transport import safe_error


class Log:
    def __init__(self, events, visible=True): self.events, self.visible = events, visible
    def write(self, text):
        if text.strip() and self.visible: self.events.put(('log', text.rstrip()))
    def flush(self): pass


class ScrollableFrame(ttk.Frame):
    def __init__(self,parent):
        super().__init__(parent)
        canvas=tk.Canvas(self,highlightthickness=0)
        scrollbar=ttk.Scrollbar(self,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
        self.content=ttk.Frame(canvas,padding=12)
        window=canvas.create_window((0,0),window=self.content,anchor='nw')
        self.content.bind('<Configure>',lambda event:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda event:canvas.itemconfigure(window,width=event.width))
        def wheel(event):
            if canvas.winfo_ismapped() and event.widget.winfo_class()!='TCombobox':canvas.yview_scroll(int(-event.delta/120),'units')
        canvas.bind_all('<MouseWheel>',wheel,add='+')


class App:
    def __init__(self, root):
        self.root, self.events, self.busy = root, queue.Queue(), False
        self.session = Session(lambda text:self.events.put(('log', text)))
        root.title('WiOn → WeMo v0.2.7-dev (local)')
        root.geometry('850x790')
        root.minsize(740, 700)
        root.protocol('WM_DELETE_WINDOW', self.close)
        outer = ttk.Frame(root, padding=20); outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='WiOn → WeMo', font=('Segoe UI', 21, 'bold')).pack(anchor='w')
        ttk.Label(outer, text='RC-031W / SP-048W · Factory firmware 1.6.3 · Prebuilt app v0.2.7-dev (local)', padding=(0,4,0,10)).pack(anchor='w')
        self.access_kit = None
        self.status = tk.StringVar(value='Ready · Find a factory WiOn plug to begin.')
        ttk.Label(outer, textvariable=self.status, wraplength=750).pack(anchor='w', pady=(0,10))
        self.values = {key:tk.StringVar(value=value) for key,value in {
            'model':'', 'plug_name':'WiOn WeMo Plug', 'stock_host':'192.168.4.1', 'mac':'', 'ssid':'', 'password':'',
            'repeat':'', 'kit':str(Path(os.environ.get('LOCALAPPDATA', Path.home()))/'wion2wemo'/datetime.datetime.now().strftime('%Y%m%d-%H%M%S')),
            'second':str(Path.home()/'wion2wemo-recovery'/datetime.datetime.now().strftime('%Y%m%d-%H%M%S')/'after-loader.bin'),
            'target_host':''}.items()}
        self.default_kit=self.values['kit'].get();self.default_second=self.values['second'].get()
        self.saved_network=None;self.wifi_store=None
        self.wifi_note=tk.StringVar(value='Optional · save one network for your Windows account on this PC.')
        try:
            self.wifi_store=WindowsStore();self.saved_network=self.wifi_store.load()
            if self.saved_network:
                self.values['ssid'].set(self.saved_network[0])
                for key in ('password','repeat'):self.values[key].set(self.saved_network[1])
                self.wifi_note.set('Saved Wi-Fi filled in · ready for the next plug.')
        except CredentialError as error:self.wifi_note.set(str(error))
        access_actions=ttk.Frame(outer);access_actions.pack(anchor='w',pady=(0,8))
        self.web_access_button=ttk.Button(access_actions,text='Plug web access…',command=self.web_access)
        self.web_access_button.pack(side='left',padx=(0,8))
        self.saved_plugs_button=ttk.Button(access_actions,text='Saved plugs…',command=self.saved_plugs)
        self.saved_plugs_button.pack(side='left')
        notebook=ttk.Notebook(outer);notebook.pack(fill='both',expand=True)
        automatic_scroll=ScrollableFrame(notebook);advanced_scroll=ScrollableFrame(notebook)
        automatic=automatic_scroll.content;advanced=advanced_scroll.content
        notebook.add(automatic_scroll,text='Convert a plug');notebook.add(advanced_scroll,text='Advanced / recovery')
        self.auto_device=None
        self.values['factory_ssid']=tk.StringVar(value='')
        self.auto_summary=tk.StringVar(value='Click Find plug. If its setup hotspot is gone, enter its Wi-Fi name/password first; the app also searches that network.')
        ttk.Label(automatic,text='Find your plug, give it a name, then connect it to Wi-Fi.',font=('Segoe UI',13,'bold')).pack(anchor='w',pady=(0,12))
        choice=ttk.Frame(automatic);choice.pack(fill='x')
        self.factory_choice=ttk.Combobox(choice,textvariable=self.values['factory_ssid'],state='readonly')
        self.factory_choice.pack(side='left',fill='x',expand=True,padx=(0,8))
        self.find_button=ttk.Button(choice,text='Find plug',command=self.auto_find);self.find_button.pack(side='left')
        ttk.Label(automatic,textvariable=self.auto_summary,wraplength=740).pack(anchor='w',pady=12)
        form=ttk.Frame(automatic);form.pack(fill='x')
        for row,(label,key) in enumerate([('Model from label','model'),('Plug name','plug_name'),('Target Wi-Fi name','ssid'),('Wi-Fi password','password'),('Repeat password','repeat')]):
            self.field(form,label,key,row,secret=key in ('password','repeat'),browse=key in ('kit','second'),choices=('RC-031W','SP-048W') if key=='model' else None)
        wifi_actions=ttk.Frame(automatic);wifi_actions.pack(fill='x',pady=(6,0))
        self.save_wifi_button=ttk.Button(wifi_actions,text='Save Wi-Fi on this PC',command=self.save_wifi)
        self.save_wifi_button.pack(side='left',padx=(0,8))
        self.forget_wifi_button=ttk.Button(wifi_actions,text='Forget saved Wi-Fi',command=self.forget_wifi)
        self.forget_wifi_button.pack(side='left')
        ttk.Label(automatic,textvariable=self.wifi_note,wraplength=740).pack(anchor='w',pady=(4,0))
        self.name_preview=tk.StringVar()
        ttk.Label(automatic,textvariable=self.name_preview,wraplength=740).pack(anchor='w',pady=(6,0))
        for key in ('plug_name','mac'):self.values[key].trace_add('write',self.update_name_preview)
        self.update_name_preview()
        self.empty=tk.BooleanVar(value=False)
        ttk.Checkbutton(automatic,text='Every outlet is empty; the plug will stay powered.',variable=self.empty).pack(anchor='w',pady=12)
        self.convert_button=ttk.Button(automatic,text='Convert plug',command=self.auto_convert);self.convert_button.pack(anchor='w',pady=6)
        ttk.Label(automatic,text='The app handles both Wi-Fi connections, target-network setup and device addresses. Target Wi-Fi must permit local device communication.',wraplength=740).pack(anchor='w',pady=10)
        ttk.Label(automatic,text='Firmware is included. No extra software or internet download is needed. Recovery files are saved automatically on this computer.',wraplength=740).pack(anchor='w')
        factory = ttk.LabelFrame(advanced, text='1. Identify the factory plug', padding=10);factory.pack(fill='x', pady=5)
        self.field(factory, 'Model from label', 'model', 0, choices=('RC-031W','SP-048W'))
        self.field(factory, 'Factory address', 'stock_host', 1)
        self.field(factory, 'Confirm station MAC', 'mac', 2)
        recovery_actions=ttk.Frame(factory);recovery_actions.grid(row=3,column=0,columnspan=3,sticky='w',pady=6)
        ttk.Button(recovery_actions,text='Open existing kit…',command=self.open_kit).pack(side='left',padx=(0,8))
        self.stock_check_button=ttk.Button(recovery_actions,text='Check factory address for open kit',command=self.check_factory_address)
        self.stock_check_button.pack(side='left')
        network = ttk.LabelFrame(advanced, text='2. Prepare plug settings · no compiler required', padding=10);network.pack(fill='x', pady=5)
        for row,(label,key) in enumerate([('Plug name','plug_name'),('Target Wi-Fi name','ssid'),('Wi-Fi password','password'),('Repeat password','repeat'),('New private kit folder','kit'),('Second backup file','second')]):
            self.field(network,label,key,row,secret=key in ('password','repeat'),browse=key in ('kit','second'))
        ttk.Label(network, text='Uses bundled firmware. This step prepares settings without changing the plug.', wraplength=720).grid(row=6,column=0,columnspan=3,sticky='w',pady=(7,0))
        finish=ttk.LabelFrame(advanced,text='3. Flash and finish',padding=10);finish.pack(fill='x',pady=5)
        self.field(finish,'Verified loader address','target_host',0)
        ttk.Checkbutton(finish,text='Every outlet is empty; leave the plug powered.',variable=self.empty).grid(row=1,column=0,columnspan=3,sticky='w',pady=5)
        ttk.Label(finish,text='After loader installation, reconnect to the target network and find its address by station MAC.',wraplength=720).grid(row=2,column=0,columnspan=3,sticky='w')
        actions=ttk.Frame(advanced);actions.pack(fill='x',pady=10)
        self.buttons=[]
        for label,action in [('Identify',self.identify),('Prepare settings',self.build),('Install loader',self.loader),('Finish / verify',self.finish),('Open kit…',self.open_kit)]:
            b=ttk.Button(actions,text=label,command=action);b.pack(side='left',padx=(0,5));self.buttons.append(b)
        self.bar=ttk.Progressbar(outer,mode='indeterminate');self.bar.pack(fill='x')
        self.log=scrolledtext.ScrolledText(outer,height=5,state='disabled',wrap='word');self.log.pack(fill='x',expand=False,pady=8)
        ttk.Label(outer,text='Keep the plug powered and every outlet empty until conversion finishes.',wraplength=750).pack(anchor='w')
        self.refresh();root.after(100,self.poll)

    def web_access(self):
        if self.busy:return
        from web_access import WebAccessDialog
        return WebAccessDialog(self.root,self.access_kit)

    def saved_plugs(self):
        if self.busy:return
        from plug_library_ui import SavedPlugsDialog
        try:return SavedPlugsDialog(self.root)
        except CredentialError as error:messagebox.showerror('Saved plugs unavailable',str(error))

    def save_wifi(self):
        if self.busy or not self.wifi_store:return
        try:
            v=self.values_copy()
            self.wifi_store.save(v['ssid'],v['password'],v['repeat'])
            self.saved_network=(v['ssid'],v['password'])
            self.wifi_note.set('Saved in Windows Credential Manager · filled in next time you open the app.')
        except CredentialError as error:messagebox.showerror('Wi-Fi was not saved',str(error))

    def forget_wifi(self):
        if self.busy or not self.wifi_store:return
        try:
            self.wifi_store.forget();self.saved_network=None
            for key in ('ssid','password','repeat'):self.values[key].set('')
            self.wifi_note.set('Saved Wi-Fi forgotten. Existing plug recovery files are unchanged.')
        except CredentialError as error:messagebox.showerror('Could not forget Wi-Fi',str(error))

    def clear_unsaved_password(self, values):
        if self.saved_network!=(values['ssid'],values['password']):
            self.values['password'].set('');self.values['repeat'].set('')

    def next_plug(self):
        stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex
        if self.values['kit'].get()==self.default_kit:
            self.default_kit=str(Path(os.environ.get('LOCALAPPDATA',Path.home()))/'wion2wemo'/stamp)
            self.values['kit'].set(self.default_kit)
        if self.values['second'].get()==self.default_second:
            self.default_second=str(Path.home()/'wion2wemo-recovery'/stamp/'after-loader.bin')
            self.values['second'].set(self.default_second)
        self.empty.set(False)
        self.values['factory_ssid'].set('');self.values['mac'].set('')
        self.auto_summary.set('Plug completed. Click Find plug for the next one; confirm its model and empty outlets.')

    def prepare_retry_paths(self):
        if not self.auto_device:return
        kit=Path(self.values['kit'].get()).expanduser()
        if not kit.exists():return
        check_preflash_retry(kit,self.auto_device['station_mac'])
        w.require(str(kit)==self.default_kit,'Existing custom kit preserved. Choose a new kit folder in Advanced, or reopen its recovery controls.')
        stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex
        self.default_kit=str(kit.parent/stamp);self.values['kit'].set(self.default_kit)
        if self.values['second'].get()==self.default_second:
            self.default_second=str(Path.home()/'wion2wemo-recovery'/stamp/'after-loader.bin')
            self.values['second'].set(self.default_second)
        self.events.put(('log','Previous attempt stopped before firmware installation. Old kit preserved at '+str(kit)+'. A new private folder is ready.'))

    def update_name_preview(self,*_):
        address=self.values['mac'].get()
        try:
            _,hostname=names(self.values['plug_name'].get(),address or '00:00:00:00:00:00')
            self.name_preview.set('Network hostname: '+hostname if address else 'Network hostname: derived from the name, with a unique plug suffix after identification.')
        except w.Rejected as error:self.name_preview.set(str(error))

    def field(self,frame,label,key,row,secret=False,browse=False,choices=None):
        frame.columnconfigure(1,weight=1)
        ttk.Label(frame,text=label,width=24).grid(row=row,column=0,sticky='w',pady=3)
        if choices: widget=ttk.Combobox(frame,textvariable=self.values[key],values=choices,state='readonly')
        else: widget=ttk.Entry(frame,textvariable=self.values[key],show='•' if secret else '')
        widget.grid(row=row,column=1,sticky='ew',padx=5,pady=3)
        if browse:ttk.Button(frame,text='Browse…',command=lambda:self.browse(key)).grid(row=row,column=2,padx=3)

    def browse(self,key):
        if self.busy:return
        if key=='second':value=filedialog.asksaveasfilename(title='New second recovery file',initialfile='after-loader.bin')
        else:
            parent=filedialog.askdirectory(title='Parent folder for a NEW private kit')
            value=str(Path(parent)/('wion-kit-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))) if parent else ''
        if value:self.values[key].set(value)

    def values_copy(self):return {k:v.get() for k,v in self.values.items()}

    def work(self,action,automatic=False):
        if self.busy:return
        self.busy=True;self.automatic_operation=automatic;self.refresh();self.bar.start()
        def worker():
            try:
                with contextlib.redirect_stdout(Log(self.events,visible=not automatic)):
                    action()
            except Exception as error:
                # Only controlled validation messages are displayed; never raw URLs/worker output.
                self.events.put(('error',str(error) if isinstance(error,w.Rejected) else safe_error(error)))
            finally:self.events.put(('done',None))
        threading.Thread(target=worker,daemon=False).start()

    def auto_find(self):
        values=self.values_copy();selected=values['factory_ssid'] or None
        def action():self.events.put(('auto-found',find_factory(selected,lambda text:self.events.put(('auto-progress',text)),target_ssid=values['ssid'] or None,password=values['password'] or None)))
        self.work(action,automatic=True)

    def auto_convert(self):
        try:self.prepare_retry_paths()
        except Exception as error:
            messagebox.showerror('Recovery folder',str(error) if isinstance(error,w.Rejected) else safe_error(error));return
        values=self.values_copy();empty=self.empty.get();device=self.auto_device
        if not device or values['factory_ssid']!=device.get('selection',device['factory_ssid']):
            messagebox.showerror('Find the plug first','Choose the factory plug and click Find plug before converting.');return
        if not empty:messagebox.showerror('Empty outlets required','Unplug every load and check the empty-outlet box first.');return
        if not messagebox.askyesno('Convert this WiOn plug',device['factory_ssid']+' · '+values['model']+'\nStation MAC '+device['station_mac']+'\n\nConnect this plug to your Wi-Fi and install the included firmware? Keep the plug powered and empty.'):return
        def action():
            workflow=AutomaticSetup(device,lambda text:self.events.put(('auto-progress',text)))
            result=workflow.run(values['model'],values['ssid'],values['password'],values['repeat'],values['kit'],values['second'],empty,plug_name=values['plug_name'])
            self.events.put(('auto-complete',result))
        self.work(action,automatic=True);self.clear_unsaved_password(values)

    def identify(self):
        v=self.values_copy()
        def action():
            info=self.session.identify(v['stock_host'],v['model']);self.events.put(('identity',info))
        self.work(action)

    def check_factory_address(self):
        v=self.values_copy()
        def action():
            profile=self.session.check_factory_address(v['stock_host'])
            self.events.put(('stock-checked',profile))
        self.work(action)

    def build(self):
        v=self.values_copy()
        self.work(lambda:self.session.build(v['kit'],v['mac'],v['ssid'],v['password'],v['repeat'],plug_name=v['plug_name']))
        self.clear_unsaved_password(v)

    def loader(self):
        v=self.values_copy();empty=self.empty.get()
        if not empty:messagebox.showerror('Empty outlets required','Unplug every load and check the empty-outlet box first.');return
        if not messagebox.askyesno('Install loader','Connect to a network reaching the checked factory address. This changes the plug firmware; recovery may require opening it. Install the identity-checked loader?'):return
        self.work(lambda:self.session.install_loader(v['second'],empty))

    def finish(self):
        v=self.values_copy();empty=self.empty.get()
        if not empty:messagebox.showerror('Empty outlets required','Confirm every outlet remains empty first.');return
        if not messagebox.askyesno('Finish conversion','Connect to the destination network. Verify this address belongs to the station MAC, then continue. Backups and image checks run before the boot change.'):return
        def action():
            self.session.finish(v['target_host'],v['second'],empty)
            self.events.put(('web-access',str(self.session.kit)))
        self.work(action)

    def open_kit(self):
        path=filedialog.askdirectory(title='Open existing private kit')
        if not path:return
        self.values['kit'].set(path)
        def action():
            profile=self.session.load(path);self.events.put(('loaded',profile))
        self.work(action)

    def refresh(self):
        for button in (self.save_wifi_button,self.forget_wifi_button):
            button.configure(state='normal' if not self.busy and self.wifi_store else 'disabled')
        self.find_button.configure(state='disabled' if self.busy else 'normal')
        self.convert_button.configure(state='normal' if not self.busy and self.auto_device else 'disabled')
        self.stock_check_button.configure(state='normal' if not self.busy and self.session.kit else 'disabled')
        self.web_access_button.configure(state='disabled' if self.busy else 'normal')
        self.saved_plugs_button.configure(state='disabled' if self.busy else 'normal')
        phases=[{'new','identified'},{'identified'},{'ready'},{'loader','verify'},{'new','identified','blocked','ready','loader','verify','done'}]
        for button,allowed in zip(self.buttons,phases):button.configure(state='normal' if not self.busy and self.session.phase in allowed else 'disabled')

    def poll(self):
        while not self.events.empty():
            kind,value=self.events.get()
            if kind=='auto-progress':
                self.status.set(value)
                self.log.configure(state='normal');self.log.insert('end',value+'\n');self.log.see('end');self.log.configure(state='disabled')
            elif kind=='log':
                self.log.configure(state='normal');self.log.insert('end',value+'\n');self.log.see('end');self.log.configure(state='disabled')
            elif kind=='auto-found':
                self.factory_choice.configure(values=[x['ssid'] for x in value['choices']])
                if value['needs_selection']:
                    self.auto_device=None;self.status.set('Choose your plug, then click Find plug again.')
                else:
                    self.auto_device=value;self.values['factory_ssid'].set(value.get('selection',value['factory_ssid']));self.values['mac'].set(value['station_mac'])
                    if value.get('mode')=='lan':self.values['ssid'].set(value['lan_ssid'])
                    elif not self.values['ssid'].get():self.values['ssid'].set(value.get('original_ssid',''))
                    self.auto_summary.set(value['factory_ssid']+' · firmware '+value['info']['firmware']+' · station '+value['station_mac'])
                    self.status.set('Plug identified · enter target Wi-Fi and convert.')
            elif kind=='auto-complete':
                self.access_kit=value['kit']
                from web_access import WebAccessDialog
                WebAccessDialog(self.root,self.access_kit)
                self.auto_device=None;self.next_plug()
                self.events.put(('log','Recovery files saved to '+value['kit']))
                self.status.set('Tasmota verified · computer network restored.' if value['computer_network_restored'] else 'Plug verified · computer Wi-Fi needs attention; see the log.')
            elif kind=='web-access':
                self.access_kit=value
                from web_access import WebAccessDialog
                WebAccessDialog(self.root,self.access_kit)
            elif kind=='identity':
                self.values['mac'].set(value.get('station_mac_candidate',value['mac']))
                self.status.set('Identified '+value['identity']+' · review the model and station MAC, then prepare settings.')
            elif kind in ('loaded','stock-checked'):
                self.access_kit=str(self.session.kit)
                self.values['stock_host'].set(value['stock_host'])
                self.values['mac'].set(value['mac']);self.values['target_host'].set(value['target_host'])
                self.values['plug_name'].set(value.get('plug_name','WiOn WeMo Plug'))
            elif kind=='error':
                self.status.set('Stopped · '+value);messagebox.showerror('Stopped',value)
            elif kind=='done':
                self.busy=False;self.bar.stop();self.refresh()
                messages={'ready':'Settings ready · reach the checked factory address, then install loader.',
                          'loader':'Loader handoff · reconnect to target network, enter verified address, then Finish.',
                          'done':'Tasmota verified · test physical button and OFF after a cold power cycle.',
                          'verify':'Previous boot change recorded · Finish will verify only.'}
                if not self.automatic_operation and self.session.phase in messages:self.status.set(messages[self.session.phase])
        self.root.after(100,self.poll)

    def close(self):
        if self.busy:messagebox.showinfo('Operation running','Wait for the current operation to finish. Do not interrupt a firmware write.');return
        self.root.destroy()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--smoke-test',action='store_true');parser.add_argument('--verify-bundle',action='store_true');args=parser.parse_args()
    if args.verify_bundle:
        from verify_release import verify
        verify();return
    lock=None;kernel=None
    if os.name=='nt':
        import ctypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p];kernel.CreateMutexW.restype=ctypes.c_void_p
        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        lock=kernel.CreateMutexW(None,False,'Local\\WiOn2WeMo-AutoSetup')
        if ctypes.get_last_error()==183:
            root=tk.Tk();root.withdraw();messagebox.showerror('Already running','Another WiOn2WeMo window is already running.');root.destroy();kernel.CloseHandle(lock);return
    try:
        root=tk.Tk();App(root)
        if args.smoke_test:root.after(800,root.destroy)
        root.mainloop()
    finally:
        if lock:kernel.CloseHandle(lock)


if __name__=='__main__':main()
