"""Saved plug library. All edits are local; no device commands are sent."""
from pathlib import Path
import os
from urllib.parse import urlsplit
from saved_plugs import PlugStore, CredentialError, validated
from web_access import Access, WebAccessDialog, load_access, private_url


class SavedPlugsDialog:
    def __init__(self,parent,store=None):
        import tkinter as tk
        from tkinter import ttk,filedialog,messagebox
        self.tk=tk;self.ttk=ttk;self.filedialog=filedialog;self.messagebox=messagebox
        self.store=store if store is not None else PlugStore()
        self.window=tk.Toplevel(parent);self.window.title('Saved plugs')
        self.window.geometry('820x400');self.window.minsize(700,350);self.window.transient(parent)
        frame=ttk.Frame(self.window,padding=16);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='Saved plugs',font=('Segoe UI',15,'bold')).pack(anchor='w',pady=(0,10))
        self.tree=ttk.Treeview(frame,columns=('name','mac','address'),show='headings',selectmode='browse',height=9)
        for key,title,width in (('name','Plug name',240),('mac','Station MAC',180),('address','Saved address',240)):
            self.tree.heading(key,text=title);self.tree.column(key,width=width,minwidth=120)
        scroll=ttk.Scrollbar(frame,orient='vertical',command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');self.tree.pack(fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',lambda _:self.selection_changed())
        self.tree.bind('<Double-1>',lambda _:self.open_login())
        actions=ttk.Frame(frame);actions.pack(fill='x',pady=10)
        ttk.Button(actions,text='Import saved kit…',command=self.import_kit).pack(side='left',padx=(0,6))
        self.selected_buttons=[]
        for label,action in (('Open login…',self.open_login),('Edit saved details…',self.edit),('Forget',self.forget)):
            button=ttk.Button(actions,text=label,command=action,state='disabled');button.pack(side='left',padx=(0,6));self.selected_buttons.append(button)
        ttk.Button(actions,text='Refresh',command=self.refresh).pack(side='left')
        self.note=tk.StringVar();ttk.Label(frame,textvariable=self.note,wraplength=740).pack(anchor='w')
        self.refresh()

    def selected(self):
        selection=self.tree.selection()
        return selection[0] if selection else None

    def selection_changed(self):
        state='normal' if self.selected() else 'disabled'
        for button in self.selected_buttons:button.configure(state=state)

    def refresh(self,select=None):
        self.records={}
        for item in self.tree.get_children():self.tree.delete(item)
        try:
            records=self.store.list()
            for item in records:
                self.records[item.mac]=item
                self.tree.insert('', 'end',iid=item.mac,values=(item.name,item.mac,item.url))
            if select and self.tree.exists(select):self.tree.selection_set(select)
            self.note.set('Saved for your Windows account on this PC. Forget removes only the library entry; recovery kits and plugs are unchanged.' if records else
                          'No saved plugs yet. Import a completed private kit, or use Save to library in Plug web access.')
            if self.store.skipped:self.note.set('Some saved entries could not be read and were left unchanged. Valid entries are shown.')
        except CredentialError as error:self.note.set(str(error))
        self.selection_changed()

    def current_access(self):
        address=self.selected()
        if not address:return None
        try:
            access=self.store.load(address)
            if access is None:self.refresh();return None
            return access
        except CredentialError as error:
            self.messagebox.showerror('Saved plug unavailable',str(error),parent=self.window)
            return None

    def import_kit(self):
        initial=Path(os.environ.get('LOCALAPPDATA',Path.home()))/'wion2wemo'
        path=self.filedialog.askdirectory(parent=self.window,title='Choose a completed plug’s private kit',initialdir=str(initial))
        if not path:return
        try:
            access=load_access(path)
            validated(access)
            existing=self.store.load(access.mac)
            if existing and not self.messagebox.askyesno('Replace saved login',
                    'Replace the saved login for '+access.name+' ('+access.mac+') with this kit? The plug itself will not change.',parent=self.window):return
            self.store.save(access)
        except Exception:
            self.messagebox.showerror('Could not import plug','Select the original private kit for a verified completed plug. No plug or recovery files were changed.',parent=self.window)
            return
        self.refresh(select=access.mac)

    def open_login(self):
        access=self.current_access()
        if access:WebAccessDialog(self.window,access=access,store=self.store)

    def edit(self):
        access=self.current_access()
        if access:EditSavedPlug(self.window,self.store,access,lambda:self.refresh(select=access.mac))

    def forget(self):
        summary=self.records.get(self.selected())
        if not summary:return
        if not self.messagebox.askyesno('Forget saved plug','Remove '+summary.name+' ('+summary.mac+') from this PC’s library? Its private recovery kits and the plug will stay unchanged.',parent=self.window):return
        try:self.store.forget(summary.mac)
        except CredentialError as error:
            self.messagebox.showerror('Could not forget plug',str(error),parent=self.window);return
        self.refresh()


class EditSavedPlug:
    def __init__(self,parent,store,access,changed):
        import tkinter as tk
        from tkinter import ttk,messagebox
        self.store=store;self.original=access;self.changed=changed;self.messagebox=messagebox
        self.window=tk.Toplevel(parent);self.window.title('Edit saved plug details');self.window.geometry('600x390');self.window.minsize(560,390);self.window.transient(parent)
        frame=ttk.Frame(self.window,padding=18);frame.pack(fill='both',expand=True);frame.columnconfigure(1,weight=1)
        self.values={key:tk.StringVar(value=value) for key,value in {'name':access.name,'mac':access.mac,'ip':urlsplit(access.url).hostname,'username':access.username,'password':access.password}.items()}
        for row,(key,label) in enumerate((('name','Saved name'),('mac','Station MAC'),('ip','Current private IP'),('username','Username'),('password','Password'))):
            ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w',padx=(0,12),pady=6)
            entry=ttk.Entry(frame,textvariable=self.values[key],state='readonly' if key=='mac' else 'normal',show='•' if key=='password' else '')
            entry.grid(row=row,column=1,sticky='ew',pady=6)
            if key=='password':self.password_entry=entry
        self.show=tk.BooleanVar(value=False)
        ttk.Checkbutton(frame,text='Show password',variable=self.show,command=lambda:self.password_entry.configure(show='' if self.show.get() else '•')).grid(row=5,column=1,sticky='w')
        ttk.Label(frame,text='These edits update only the saved login on this PC. They do not rename, reconfigure, or change the password on the plug.',wraplength=520).grid(row=6,column=0,columnspan=2,sticky='w',pady=16)
        ttk.Button(frame,text='Save changes',command=self.save).grid(row=7,column=1,sticky='e')
        self.window.protocol('WM_DELETE_WINDOW',self.close)

    def save(self):
        try:
            access=validated(Access(self.values['name'].get(),self.original.mac,self.original.hostname,
                    private_url(self.values['ip'].get()),self.values['password'].get(),self.values['username'].get()))
            self.store.save(access)
        except CredentialError as error:
            self.messagebox.showerror('Could not save details',str(error),parent=self.window);return
        self.changed();self.close()

    def close(self):
        for value in self.values.values():value.set('')
        self.original=None;self.window.destroy()
