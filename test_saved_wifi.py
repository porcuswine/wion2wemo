"""Credential-store lifecycle and repeated-plug UI checks; no network or flashing."""
import os
import unittest
import uuid
from unittest.mock import Mock, patch
from saved_wifi import WindowsStore, CredentialError, validate
try:
    from gui import App
except ModuleNotFoundError as error:
    if error.name not in ('tkinter','_tkinter'):raise
    App=None


class Value:
    def __init__(self, value=''):self.value=value
    def get(self):return self.value
    def set(self, value):self.value=value


class SavedWiFiTests(unittest.TestCase):
    def app(self):
        if App is None:self.skipTest('Tk is unavailable; UI checks run in native Windows CI')
        a=App.__new__(App);a.busy=False;a.wifi_store=Mock();a.saved_network=None
        a.values={k:Value(v) for k,v in {'ssid':'Test network','password':'example-password','repeat':'example-password',
            'kit':'original-kit','second':'original-backup','factory_ssid':'ECO-78000001','mac':'38:2b:78:00:00:01'}.items()}
        a.wifi_note=Value();a.empty=Value(True);a.auto_summary=Value()
        a.default_kit='original-kit';a.default_second='original-backup'
        return a

    def test_password_confirmation_and_byte_limits(self):
        validate('Test network','example-password','example-password')
        for args in [('', 'example-password','example-password'),('é'*17,'example-password','example-password'),
                     ('Test','short','short'),('Test','example-password','mismatch'),('Test\x00','example-password','example-password')]:
            with self.assertRaises(CredentialError):validate(*args)

    def test_save_is_explicit_and_forget_clears_form(self):
        a=self.app();a.wifi_store.save.assert_not_called();a.save_wifi()
        a.wifi_store.save.assert_called_once_with('Test network','example-password','example-password')
        self.assertEqual(a.saved_network,('Test network','example-password'))
        a.clear_unsaved_password(a.values_copy());self.assertEqual(a.values['password'].get(),'example-password')
        a.forget_wifi();a.wifi_store.forget.assert_called_once()
        self.assertIsNone(a.saved_network)
        self.assertTrue(all(not a.values[k].get() for k in ('ssid','password','repeat')))

    def test_failed_save_and_forget_do_not_claim_success_or_discard_memory(self):
        a=self.app();a.saved_network=('Prior','prior-password')
        a.wifi_store.save.side_effect=CredentialError('Save failed')
        a.wifi_store.forget.side_effect=CredentialError('Forget failed')
        with patch('gui.messagebox.showerror') as error:
            a.save_wifi();a.forget_wifi();self.assertEqual(error.call_count,2)
        self.assertEqual(a.saved_network,('Prior','prior-password'))
        self.assertEqual(a.values['password'].get(),'example-password')

    def test_unsaved_or_changed_password_is_cleared(self):
        for saved in (None,('Other network','example-password'),('Test network','old-password')):
            a=self.app();a.saved_network=saved;a.clear_unsaved_password(a.values_copy())
            self.assertEqual(a.values['password'].get(),'');self.assertEqual(a.values['repeat'].get(),'')

    def test_next_plug_gets_fresh_paths_and_requires_empty_confirmation(self):
        a=self.app();a.next_plug();first=a.values['kit'].get()
        self.assertNotEqual(first,'original-kit');self.assertNotEqual(a.values['second'].get(),'original-backup')
        self.assertFalse(a.empty.get());self.assertEqual(a.values['mac'].get(),'')
        self.assertEqual(a.values['ssid'].get(),'Test network')
        a.next_plug();self.assertNotEqual(a.values['kit'].get(),first)

    def test_custom_recovery_paths_are_preserved(self):
        a=self.app();a.values['kit'].set('custom-kit');a.values['second'].set('custom-backup');a.next_plug()
        self.assertEqual(a.values['kit'].get(),'custom-kit');self.assertEqual(a.values['second'].get(),'custom-backup')

    @unittest.skipUnless(os.name=='nt','Native Windows Credential Manager')
    def test_native_save_restart_replace_and_forget(self):
        target='porcuswine/wion2wemo/test-'+uuid.uuid4().hex
        store=WindowsStore(target);self.addCleanup(store.forget)
        self.assertIsNone(store.load())
        store.save('Test café','synthetic-password','synthetic-password')
        self.assertEqual(WindowsStore(target).load(),('Test café','synthetic-password'))
        with self.assertRaises(CredentialError):store.save('Changed','synthetic-password','mismatch')
        self.assertEqual(store.load(),('Test café','synthetic-password'))
        store.save('Replacement','replacement-password','replacement-password')
        self.assertEqual(store.load(),('Replacement','replacement-password'))
        store.forget();self.assertIsNone(WindowsStore(target).load());store.forget()
