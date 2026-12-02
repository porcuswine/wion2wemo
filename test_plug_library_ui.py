"""Library user actions against an in-memory Credential Manager API; no device I/O."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import plug_library_ui as ui
from saved_plugs import PlugStore, CredentialError
from test_saved_plugs import FakeAPI,sample
from web_access import WebAccessDialog


class Value:
    def __init__(self,value=''):self.value=value
    def get(self):return self.value
    def set(self,value):self.value=value


class Tree:
    def __init__(self):self.rows={};self.chosen=()
    def get_children(self):return list(self.rows)
    def delete(self,item):self.rows.pop(item);self.chosen=()
    def insert(self,parent,index,iid,values):self.rows[iid]=values
    def exists(self,item):return item in self.rows
    def selection_set(self,item):self.chosen=(item,)
    def selection(self):return self.chosen


class LibraryActionTests(unittest.TestCase):
    def setUp(self):
        api=FakeAPI();self.store=PlugStore(api=api,get_error=lambda:api.error)
        self.dialog=ui.SavedPlugsDialog.__new__(ui.SavedPlugsDialog)
        d=self.dialog;d.store=self.store;d.tree=Tree();d.window=Mock();d.note=Value()
        d.filedialog=Mock();d.messagebox=Mock();d.selected_buttons=[Mock(),Mock(),Mock()]
        d.filedialog.askdirectory.return_value='/synthetic-private-kit';d.refresh()
    def test_import_lists_metadata_and_reopens_login_without_kit(self):
        with patch.object(ui,'load_access',return_value=sample()) as read,patch('socket.socket',side_effect=AssertionError('No network')):
            self.dialog.import_kit();read.assert_called_once_with('/synthetic-private-kit')
        self.assertEqual(self.dialog.tree.rows[sample().mac],(sample().name,sample().mac,sample().url))
        self.assertNotIn(sample().password,repr(self.dialog.tree.rows))
        with patch.object(ui,'WebAccessDialog') as show:
            self.dialog.open_login();show.assert_called_once_with(self.dialog.window,access=sample(),store=self.store)
    def test_incomplete_import_and_cancelled_replacement_preserve_entry(self):
        self.store.save(sample());self.dialog.refresh(select=sample().mac)
        with patch.object(ui,'load_access',return_value=sample(url='')):
            self.dialog.import_kit()
        self.assertEqual(self.store.load(sample().mac),sample())
        self.dialog.messagebox.askyesno.return_value=False
        with patch.object(ui,'load_access',return_value=sample(password='replacement')):
            self.dialog.import_kit()
        self.assertEqual(self.store.load(sample().mac),sample())
    def test_forget_never_loads_password_or_deletes_recovery_files(self):
        self.store.save(sample());self.store.save(sample(2));self.dialog.refresh(select=sample().mac)
        with tempfile.TemporaryDirectory() as root:
            recovery=Path(root)/'recovery.bin';recovery.write_bytes(b'fixture-backup')
            with patch.object(self.store,'load',side_effect=AssertionError('Forget needs no password')),patch('socket.socket',side_effect=AssertionError('No network')):
                self.dialog.messagebox.askyesno.return_value=False;self.dialog.forget()
                self.assertEqual(len(self.store.list()),2)
                self.dialog.messagebox.askyesno.return_value=True;self.dialog.forget()
            self.assertEqual(recovery.read_bytes(),b'fixture-backup')
        self.assertEqual(len(self.store.list()),1);self.assertEqual(self.store.load(sample(2).mac),sample(2))
    def test_edit_updates_only_local_login_and_clears_dialog_fields(self):
        self.store.save(sample())
        edit=ui.EditSavedPlug.__new__(ui.EditSavedPlug)
        edit.store=self.store;edit.original=sample();edit.changed=Mock();edit.window=Mock();edit.messagebox=Mock()
        edit.values={key:Value(value) for key,value in {'name':'New saved name','ip':'192.0.2.99','username':'updated','password':'new-local-password'}.items()}
        with patch('socket.socket',side_effect=AssertionError('No network')):edit.save()
        result=self.store.load(sample().mac)
        self.assertEqual((result.name,result.url,result.username,result.password),('New saved name','http://192.0.2.99/','updated','new-local-password'))
        edit.changed.assert_called_once();self.assertIsNone(edit.original)
        self.assertTrue(all(v.get()=='' for v in edit.values.values()))
    def test_bad_local_address_does_not_overwrite_saved_login(self):
        self.store.save(sample())
        edit=ui.EditSavedPlug.__new__(ui.EditSavedPlug)
        edit.store=self.store;edit.original=sample();edit.changed=Mock();edit.window=Mock();edit.messagebox=Mock()
        edit.values={key:Value(value) for key,value in {'name':'New','ip':'8.8.8.8','username':'admin','password':'replacement'}.items()}
        edit.save();edit.changed.assert_not_called();self.assertEqual(self.store.load(sample().mac),sample())
    def test_web_access_save_is_explicit_and_does_not_put_password_in_note(self):
        dialog=WebAccessDialog.__new__(WebAccessDialog);dialog.store=self.store;dialog.access=sample();dialog.note=Value()
        self.assertEqual(self.store.list(),[])
        dialog.save_to_library();self.assertEqual(self.store.load(sample().mac),sample())
        self.assertNotIn(sample().password,dialog.note.get())
        with patch.object(self.store,'save',side_effect=CredentialError('Controlled save failure')):
            dialog.save_to_library();self.assertEqual(dialog.note.get(),'Controlled save failure')
    @unittest.skipUnless(os.name=='nt','Native Windows Tk; local work is not uploaded for CI')
    def test_native_library_and_edit_widgets_keep_password_masked(self):
        import tkinter as tk
        root=tk.Tk();root.withdraw();self.addCleanup(root.destroy)
        self.store.save(sample());self.store.save(sample(2))
        dialog=ui.SavedPlugsDialog(root,self.store);self.addCleanup(dialog.window.destroy)
        root.update();self.assertEqual(len(dialog.tree.get_children()),2)
        dialog.tree.selection_set(sample().mac);dialog.selection_changed()
        self.assertTrue(all(str(button.cget('state'))=='normal' for button in dialog.selected_buttons))
        edit=ui.EditSavedPlug(dialog.window,self.store,sample(),Mock());self.addCleanup(edit.close)
        root.update();self.assertTrue(edit.password_entry.cget('show'))
        with patch.object(ui,'WebAccessDialog') as show:dialog.open_login();show.assert_called_once()
