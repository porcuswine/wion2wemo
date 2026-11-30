"""Native desktop front end for the checked WiOn converter."""
import argparse
import contextlib
import datetime
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from gui_backend import Session
import wion_flash as w


class Log:
    def __init__(self, events): self.events = events
    def write(self, text):
        if text.strip(): self.events.put(('log', text.rstrip()))
    def flush(self): pass


class App:
    def __init__(self, root):
        self.root, self.events, self.busy = root, queue.Queue(), False
        self.session = Session(lambda text:self.events.put(('log', text)))
        root.title('WiOn → WeMo')
        root.geometry('820x790')
        root.minsize(740, 700)
        root.protocol('WM_DELETE_WINDOW', self.close)
        outer = ttk.Frame(root, padding=20); outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='WiOn → WeMo', font=('Segoe UI', 21, 'bold')).pack(anchor='w')
        ttk.Label(outer, text='Factory RC-031W / SP-048W · firmware 1.6.3', padding=(0,4,0,10)).pack(anchor='w')
        self.status = tk.StringVar(value='1 · Connect to the factory plug hotspot, then identify it.')
        ttk.Label(outer, textvariable=self.status, wraplength=750).pack(anchor='w', pady=(0,10))
        self.values = {key:tk.StringVar(value=value) for key,value in {
            'model':'RC-031W', 'stock_host':'192.168.4.1', 'mac':'', 'ssid':'', 'password':'',
            'repeat':'', 'kit':str(Path(os.environ.get('LOCALAPPDATA', Path.home()))/'wion2wemo'/datetime.datetime.now().strftime('%Y%m%d-%H%M%S')),
            'second':str(Path.home()/'wion2wemo-recovery'/datetime.datetime.now().strftime('%Y%m%d-%H%M%S')/'after-loader.bin'),
            'target_host':''}.items()}
        factory = ttk.LabelFrame(outer, text='1. Identify the factory plug', padding=10);factory.pack(fill='x', pady=5)
        self.field(factory, 'Model from label', 'model', 0, choices=('RC-031W','SP-048W'))
        self.field(factory, 'Factory address', 'stock_host', 1)
        self.field(factory, 'Confirm station MAC', 'mac', 2)
        network = ttk.LabelFrame(outer, text='2. Build images · reconnect to internet first', padding=10);network.pack(fill='x', pady=5)
        for row,(label,key) in enumerate([('Target Wi-Fi name','ssid'),('Wi-Fi password','password'),('Repeat password','repeat'),('New private kit folder','kit'),('Second backup file','second')]):
            self.field(network,label,key,row,secret=key in ('password','repeat'),browse=key in ('kit','second'))
        ttk.Label(network, text='Windows builds require WSL2, Python/Git in WSL, and Docker Desktop WSL integration.', wraplength=720).grid(row=5,column=0,columnspan=3,sticky='w',pady=(7,0))
        finish=ttk.LabelFrame(outer,text='3. Flash and finish',padding=10);finish.pack(fill='x',pady=5)
        self.field(finish,'Verified loader address','target_host',0)
        self.empty=tk.BooleanVar(value=False)
        ttk.Checkbutton(finish,text='Every outlet is empty; leave the plug powered.',variable=self.empty).grid(row=1,column=0,columnspan=3,sticky='w',pady=5)
        ttk.Label(finish,text='After loader installation, reconnect to the target network and find its address by station MAC.',wraplength=720).grid(row=2,column=0,columnspan=3,sticky='w')
        actions=ttk.Frame(outer);actions.pack(fill='x',pady=10)
        self.buttons=[]
        for label,action in [('Identify',self.identify),('Build images',self.build),('Install loader',self.loader),('Finish / verify',self.finish),('Open kit…',self.open_kit)]:
            b=ttk.Button(actions,text=label,command=action);b.pack(side='left',padx=(0,5));self.buttons.append(b)
        self.bar=ttk.Progressbar(outer,mode='indeterminate');self.bar.pack(fill='x')
        self.log=scrolledtext.ScrolledText(outer,height=7,state='disabled',wrap='word');self.log.pack(fill='both',expand=True,pady=8)
        ttk.Label(outer,text='Recovery copies are post-loader. Prefer a second disk. Interrupted boot changes can require wired recovery.',wraplength=750).pack(anchor='w')
        self.refresh();root.after(100,self.poll)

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

    def work(self,action):
        if self.busy:return
        self.busy=True;self.refresh();self.bar.start()
        def worker():
            try:
                with contextlib.redirect_stdout(Log(self.events)):
                    action()
            except Exception as error:
                # Only controlled validation messages are displayed; never raw URLs/worker output.
                self.events.put(('error',str(error) if isinstance(error,w.Rejected) else type(error).__name__+'; inspect the private kit and journal. No automatic retry.'))
            finally:self.events.put(('done',None))
        threading.Thread(target=worker,daemon=False).start()

    def identify(self):
        v=self.values_copy()
        def action():
            info=self.session.identify(v['stock_host'],v['model']);self.events.put(('identity',info))
        self.work(action)

    def build(self):
        v=self.values_copy()
        if not messagebox.askokcancel('Build private images','Reconnect this computer to internet access. Docker must be running and available in WSL. Building does not flash the plug. Continue?'):return
        self.work(lambda:self.session.build(v['kit'],v['mac'],v['ssid'],v['password'],v['repeat']))
        self.values['password'].set('');self.values['repeat'].set('')

    def loader(self):
        v=self.values_copy();empty=self.empty.get()
        if not empty:messagebox.showerror('Empty outlets required','Unplug every load and check the empty-outlet box first.');return
        if not messagebox.askyesno('Install loader','Reconnect to the factory plug network. This changes the plug firmware; recovery may require opening it. Install the identity-checked loader?'):return
        self.work(lambda:self.session.install_loader(v['second'],empty))

    def finish(self):
        v=self.values_copy();empty=self.empty.get()
        if not empty:messagebox.showerror('Empty outlets required','Confirm every outlet remains empty first.');return
        if not messagebox.askyesno('Finish conversion','Connect to the destination network. Verify this address belongs to the station MAC, then continue. Backups and image checks run before the boot change.'):return
        self.work(lambda:self.session.finish(v['target_host'],v['second'],empty))

    def open_kit(self):
        path=filedialog.askdirectory(title='Open existing private kit')
        if not path:return
        self.values['kit'].set(path)
        def action():
            profile=self.session.load(path);self.events.put(('loaded',profile))
        self.work(action)

    def refresh(self):
        phases=[{'new','identified'},{'identified'},{'ready'},{'loader','verify'},{'new','identified','blocked','ready','loader','verify','done'}]
        for button,allowed in zip(self.buttons,phases):button.configure(state='normal' if not self.busy and self.session.phase in allowed else 'disabled')

    def poll(self):
        while not self.events.empty():
            kind,value=self.events.get()
            if kind=='log':
                self.log.configure(state='normal');self.log.insert('end',value+'\n');self.log.see('end');self.log.configure(state='disabled')
            elif kind=='identity':
                self.values['mac'].set(value.get('station_mac_candidate',value['mac']))
                self.status.set('Identified '+value['identity']+' · review the model and station MAC, then build.')
            elif kind=='loaded':
                self.values['mac'].set(value['mac']);self.values['target_host'].set(value['target_host'])
            elif kind=='error':
                self.status.set('Stopped · '+value);messagebox.showerror('Stopped',value)
            elif kind=='done':
                self.busy=False;self.bar.stop();self.refresh()
                messages={'ready':'Images ready · reconnect to factory Wi-Fi, then install loader.',
                          'loader':'Loader handoff · reconnect to target network, enter verified address, then Finish.',
                          'done':'Tasmota verified · test physical button and OFF after a cold power cycle.',
                          'verify':'Previous boot change recorded · Finish will verify only.'}
                if self.session.phase in messages:self.status.set(messages[self.session.phase])
        self.root.after(100,self.poll)

    def close(self):
        if self.busy:messagebox.showinfo('Operation running','Wait for the current operation to finish. Do not interrupt a firmware write.');return
        self.root.destroy()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--smoke-test',action='store_true');args=parser.parse_args()
    root=tk.Tk();App(root)
    if args.smoke_test:root.after(800,root.destroy)
    root.mainloop()


if __name__=='__main__':main()
