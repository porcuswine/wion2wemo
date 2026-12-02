"""Read saved plug web credentials locally; never contact or modify a plug."""
from dataclasses import dataclass, field
import ipaddress
import json
from pathlib import Path
import webbrowser
import wion_flash as w


@dataclass(frozen=True)
class Access:
    name: str
    mac: str
    hostname: str
    url: str
    password: str = field(repr=False)
    username: str = 'admin'


def private_url(address):
    try:
        ip = ipaddress.IPv4Address(address)
    except (ValueError, TypeError, ipaddress.AddressValueError):
        return ''
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return ''
    return 'http://' + str(ip) + '/'


def load_access(kit):
    directory, profile, _ = w.load_package(kit)
    password = profile.get('web_password')
    w.require(isinstance(password, str) and len(password) == 32 and
              all(c.isascii() and (c.isalnum() or c in '-_') for c in password),
              'The saved kit has no valid web password. Keep the original kit.')
    verified = []
    for path in sorted(directory.glob('journal-*.json')):
        for event in json.loads(path.read_text()):
            if event.get('phase') == 'tasmota_verified' and event.get('mac'):
                if w.mac(event['mac']) == profile['mac']:
                    url = private_url(event.get('ip'))
                    if url:
                        verified.append((event.get('time', ''), url))
    url = max(verified, default=('', ''))[1]
    return Access(profile.get('plug_name', 'WiOn WeMo Plug'), profile['mac'],
                  profile.get('hostname', ''), url, password)


class WebAccessDialog:
    def __init__(self, parent, kit=None, *, access=None, store=None):
        import tkinter as tk
        from tkinter import ttk, filedialog
        self.tk = tk
        self.filedialog = filedialog
        self.window = tk.Toplevel(parent)
        self.window.title('Plug web access')
        self.window.geometry('680x580')
        self.window.minsize(620, 560)
        self.window.transient(parent)
        from saved_plugs import PlugStore, CredentialError
        try:
            self.store = store if store is not None else PlugStore()
        except CredentialError:
            self.store = None
        self.access = None
        self.values = {key: tk.StringVar() for key in ('name', 'mac', 'hostname', 'url', 'username', 'password')}
        self.show = tk.BooleanVar(value=False)
        self.note = tk.StringVar(value='Choose a saved plug to see its web login.')
        frame = ttk.Frame(self.window, padding=18)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text='Plug web access', font=('Segoe UI', 15, 'bold')).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 10))
        for row, (label, key) in enumerate((('Plug name', 'name'), ('Station MAC', 'mac'),
                ('Expected hostname', 'hostname'), ('Saved address', 'url'),
                ('Username', 'username'), ('Password', 'password')), 1):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=(0, 10), pady=4)
            entry = ttk.Entry(frame, textvariable=self.values[key], state='readonly', show='•' if key == 'password' else '')
            entry.grid(row=row, column=1, sticky='ew', pady=4)
            if key == 'password':
                self.password_entry = entry
                self.copy_button = ttk.Button(frame, text='Copy password', command=self.copy_password, state='disabled')
                self.copy_button.grid(row=row, column=2, padx=(8, 0))
        ttk.Checkbutton(frame, text='Show password', variable=self.show, command=self.toggle_password).grid(row=7, column=1, sticky='w', pady=4)
        ttk.Label(frame, textvariable=self.note, wraplength=590).grid(row=8, column=0, columnspan=3, sticky='w', pady=10)
        actions = ttk.Frame(frame)
        actions.grid(row=9, column=0, columnspan=3, sticky='w', pady=6)
        self.open_button = ttk.Button(actions, text='Open plug web page', command=self.open_page, state='disabled')
        self.open_button.pack(side='left', padx=(0, 8))
        ttk.Button(actions, text='Open saved plug…', command=self.choose_kit).pack(side='left')
        self.save_button = ttk.Button(actions, text='Save to library', command=self.save_to_library, state='disabled')
        self.save_button.pack(side='left', padx=(8, 0))
        ttk.Label(frame, text='This is the plug’s own login, separate from Wi-Fi. Opening the page does not send the password. The saved IP may change; check the router if it no longer opens.', wraplength=590).grid(row=10, column=0, columnspan=3, sticky='w', pady=8)
        ttk.Button(frame, text='Close', command=self.close).grid(row=11, column=2, sticky='e')
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        if access is not None:
            self.display(access)
        elif kit:
            self.load(kit)

    def load(self, kit):
        self.access = None
        self.show.set(False)
        self.toggle_password()
        for value in self.values.values():
            value.set('')
        self.copy_button.configure(state='disabled')
        self.open_button.configure(state='disabled')
        self.save_button.configure(state='disabled')
        try:
            access = load_access(kit)
        except Exception:
            self.note.set('Could not read this saved kit. Select its original private folder; no plug settings were changed.')
            return
        self.display(access)

    def display(self, access):
        self.show.set(False)
        self.toggle_password()
        self.access = access
        self.save_button.configure(state='normal' if self.store and access.url else 'disabled')
        for key in self.values:
            self.values[key].set(getattr(access, key))
        self.copy_button.configure(state='normal')
        self.open_button.configure(state='normal' if access.url else 'disabled')
        self.note.set('Saved login for ' + access.name + '. Keep the password and recovery kit private.' if access.url else
                      'Saved login available. No verified final plug address was recorded; finish verification or find its current IP in the router.')

    def save_to_library(self):
        if self.store is None or self.access is None:return
        from saved_plugs import CredentialError
        try:
            self.store.save(self.access)
        except CredentialError as error:
            self.note.set(str(error));return
        self.note.set('Saved in Windows Credential Manager. Use Saved plugs to reopen this login after restarting the app.')

    def choose_kit(self):
        import os
        initial = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'wion2wemo'
        path = self.filedialog.askdirectory(parent=self.window, title='Choose this plug’s saved private kit', initialdir=str(initial))
        if path:
            self.load(path)

    def toggle_password(self):
        self.password_entry.configure(show='' if self.show.get() else '•')

    def copy_password(self):
        if self.access is None:
            return
        try:
            self.window.clipboard_clear()
            self.window.clipboard_append(self.access.password)
        except self.tk.TclError:
            self.note.set('Could not copy. Use Show password to read it here.')
            return
        self.note.set('Password copied. Paste it only into this plug’s web login; clipboard history or sync may retain it.')

    def open_page(self):
        if self.access and self.access.url:
            try:
                opened = webbrowser.open(self.access.url)
            except Exception:
                opened = False
            if not opened:
                self.note.set('Browser could not be opened. Use the displayed address in your browser.')

    def close(self):
        for value in self.values.values():
            value.set('')
        self.access = None
        self.window.destroy()
