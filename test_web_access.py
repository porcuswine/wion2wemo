"""Saved-kit web login retrieval and native GUI privacy/lifecycle checks."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import prebuilt
import web_access as a
import wion_flash as w


class WebAccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.kit = Path(self.tmp.name) / 'kit'
        request = {'model':'RC-031W','mac':'38:2b:78:00:00:01','stock_mac':'3a:2b:78:00:00:01',
                   'stock_identity':'ECO-78000001','stock_host':'192.168.4.1',
                   'ssid':'Test Wi-Fi','password':'synthetic-password','plug_name':'Desk Lamp'}
        prebuilt.create_kit(request,self.kit,lambda _:None)
        self.profile = w.load_package(self.kit)[1]

    def verified(self, address='192.0.2.20', mac='38:2b:78:00:00:01'):
        w.private_json(self.kit/'journal-test.json',[{'phase':'tasmota_verified','ip':address,'mac':mac}])

    def test_old_kit_login_is_read_only_and_never_logged(self):
        self.verified()
        before = {p.name:p.read_bytes() for p in self.kit.iterdir()}
        output = io.StringIO()
        with patch('urllib.request.urlopen',side_effect=AssertionError('No network')),contextlib.redirect_stdout(output):
            access = a.load_access(self.kit)
        self.assertEqual(access.username,'admin')
        self.assertEqual(access.password,self.profile['web_password'])
        self.assertEqual(access.name,'Desk Lamp')
        self.assertEqual(access.hostname,'desk-lamp-000001')
        self.assertEqual(access.url,'http://192.0.2.20/')
        self.assertNotIn(access.password,repr(access))
        self.assertNotIn(access.password,output.getvalue())
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.kit.iterdir()})

    def test_prepared_or_loader_kit_cannot_open_unverified_address(self):
        profile=dict(self.profile,target_host='192.0.2.20')
        w.private_json(self.kit/'profile-private.json',profile)
        self.assertEqual(a.load_access(self.kit).url,'')
        w.private_json(self.kit/'journal-test.json',[{'phase':'commit_requested','ip':'192.0.2.20','mac':profile['mac']}])
        self.assertEqual(a.load_access(self.kit).url,'')

    def test_address_requires_matching_verified_identity(self):
        self.verified(mac='38:2b:78:00:00:02')
        self.assertEqual(a.load_access(self.kit).url,'')
        for address in ('https://example.com/','user:password@192.0.2.20','8.8.8.8','127.0.0.1','0.0.0.0','169.254.1.1','224.0.0.1','pending.invalid'):
            self.assertEqual(a.private_url(address),'')

    def test_latest_verified_address_wins_over_old_profile_or_journal(self):
        self.verified()
        w.private_json(self.kit/'journal-new.json',[{'phase':'tasmota_verified',
                       'ip':'192.0.2.21','mac':self.profile['mac'],'time':'2026-12-02T20:00:00+00:00'}])
        self.assertEqual(a.load_access(self.kit).url,'http://192.0.2.21/')

    def test_password_must_be_the_saved_valid_web_password(self):
        for value in (None,'','short','x'*31+'\n'):
            profile=dict(self.profile,web_password=value)
            w.private_json(self.kit/'profile-private.json',profile)
            with self.assertRaises(w.Rejected):a.load_access(self.kit)

    @unittest.skipUnless(os.name=='nt','Native Windows Tk widgets')
    def test_dialog_masks_on_open_and_reload_copy_and_browser_are_explicit(self):
        import tkinter as tk
        self.verified()
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        with patch.object(a.webbrowser,'open',return_value=True) as browser:
            dialog=a.WebAccessDialog(root,self.kit);self.addCleanup(dialog.close)
            root.update()
            self.assertTrue(dialog.password_entry.cget('show'))
            browser.assert_not_called()
            dialog.show.set(True);dialog.toggle_password()
            self.assertEqual(dialog.password_entry.cget('show'),'')
            dialog.load(self.kit)
            self.assertFalse(dialog.show.get());self.assertTrue(dialog.password_entry.cget('show'))
            dialog.copy_password();self.assertEqual(root.clipboard_get(),self.profile['web_password'])
            self.assertNotIn(self.profile['web_password'],dialog.note.get())
            dialog.open_page();browser.assert_called_once_with('http://192.0.2.20/')
            dialog.load(Path(self.tmp.name)/'missing')
            self.assertIsNone(dialog.access)
            self.assertEqual(dialog.values['password'].get(),'')
            self.assertEqual(str(dialog.open_button.cget('state')),'disabled')
            self.assertEqual(str(dialog.copy_button.cget('state')),'disabled')

    @unittest.skipUnless(os.name=='nt','Native Windows Tk widgets')
    def test_completion_keeps_finished_kit_when_form_resets_for_next_plug(self):
        import tkinter as tk
        import gui
        self.verified()
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        with patch.object(gui,'WindowsStore') as store:
            store.return_value.load.return_value=None
            app=gui.App(root)
        old_default=app.values['kit'].get()
        with patch.object(a,'WebAccessDialog') as dialog:
            app.events.put(('auto-complete',{'kit':str(self.kit),'computer_network_restored':True}))
            app.poll()
            dialog.assert_called_once_with(root,str(self.kit))
        self.assertEqual(app.access_kit,str(self.kit))
        self.assertNotEqual(app.values['kit'].get(),old_default)
        with patch.object(a,'WebAccessDialog') as dialog:
            app.web_access();dialog.assert_called_once_with(root,str(self.kit))
        self.assertNotIn(self.profile['web_password'],app.log.get('1.0','end'))
