"""Credential Manager ABI emulation plus optional native current-user checks."""
import contextlib
import ctypes as c
import io
import json
import os
import unittest
import uuid
from unittest.mock import patch
from saved_wifi import Credential, CredentialError, NOT_FOUND
from saved_plugs import PlugStore, PREFIX, Summary, validated
from web_access import Access


def sample(index=1,**changes):
    data={'name':'Test plug '+str(index),'mac':'38:2b:78:00:00:'+format(index,'02x'),
          'hostname':'test-plug-'+str(index),'url':'http://192.0.2.'+str(index+10)+'/',
          'username':'admin','password':'synthetic-private-password-'+str(index)}
    data.update(changes)
    return Access(**data)


class FakeAPI:
    def __init__(self):
        self.records={};self.error=NOT_FOUND;self.fail=None;self.returned=[];self.entries=[];self.calls=[];self.freed=[]
    def make(self,target,data,user):
        blob=(c.c_ubyte*len(data)).from_buffer_copy(data)
        entry=Credential(Type=1,TargetName=target,CredentialBlobSize=len(data),CredentialBlob=blob,UserName=user)
        self.returned.append(blob);self.entries.append(entry)
        return c.pointer(entry)
    def CredWriteW(self,pointer,flags):
        entry=c.cast(pointer,c.POINTER(Credential)).contents
        self.calls.append(('write',entry.TargetName))
        if self.fail=='write':self.error=5;return 0
        self.records[entry.TargetName]=(c.string_at(entry.CredentialBlob,entry.CredentialBlobSize),entry.UserName)
        return 1
    def CredReadW(self,target,kind,flags,out):
        self.calls.append(('read',target))
        if self.fail=='read':self.error=5;return 0
        if target not in self.records:self.error=NOT_FOUND;return 0
        pointer=self.make(target,*self.records[target])
        c.cast(out,c.POINTER(c.POINTER(Credential)))[0]=pointer
        return 1
    def CredEnumerateW(self,filter,flags,count,out):
        self.calls.append(('enumerate',filter))
        assert filter and filter.endswith('*') and flags==0
        if self.fail=='list':self.error=5;return 0
        values=[(key,*data) for key,data in self.records.items() if key.startswith(filter[:-1])]
        if not values:self.error=NOT_FOUND;return 0
        entries=(c.POINTER(Credential)*len(values))(*[self.make(*x) for x in values])
        self.entries.append(entries)
        c.cast(count,c.POINTER(c.c_ulong))[0]=len(values)
        c.cast(out,c.POINTER(c.POINTER(c.POINTER(Credential))))[0]=c.cast(entries,c.POINTER(c.POINTER(Credential)))
        return 1
    def CredDeleteW(self,target,kind,flags):
        self.calls.append(('delete',target))
        if self.fail=='delete':self.error=5;return 0
        if target not in self.records:self.error=NOT_FOUND;return 0
        del self.records[target];return 1
    def CredFree(self,pointer):self.freed.append(pointer)


class SavedPlugTests(unittest.TestCase):
    def setUp(self):
        self.api=FakeAPI();self.store=PlugStore(api=self.api,get_error=lambda:self.api.error)
    def test_save_restart_list_update_and_forget_are_scoped_by_mac(self):
        self.store.save(sample());self.store.save(sample(2))
        restarted=PlugStore(api=self.api,get_error=lambda:self.api.error)
        self.assertEqual(restarted.load(sample().mac),sample())
        summaries=restarted.list();self.assertEqual(len(summaries),2)
        self.assertTrue(all(isinstance(x,Summary) and not hasattr(x,'password') for x in summaries))
        self.assertNotIn(sample().password,repr(summaries))
        restarted.save(sample(name='Renamed',url='http://192.0.2.99/',username='changed-user',password='changed-password'))
        self.assertEqual(restarted.load(sample().mac).password,'changed-password')
        self.assertEqual(restarted.load(sample(2).mac),sample(2))
        self.api.records['porcuswine/wion2wemo/target-wifi']=(b'unchanged-wifi','WiOn2WeMo')
        restarted.forget(sample().mac);self.assertIsNone(restarted.load(sample().mac))
        self.assertEqual(len(restarted.list()),1)
        self.assertIn('porcuswine/wion2wemo/target-wifi',self.api.records)
        restarted.forget(sample().mac)
        self.assertTrue(all(target.startswith(PREFIX) for operation,target in self.api.calls))
    def test_no_files_network_or_secret_output_and_native_read_buffers_are_wiped(self):
        output=io.StringIO()
        with patch('builtins.open',side_effect=AssertionError('No files')),patch('socket.socket',side_effect=AssertionError('No network')),contextlib.redirect_stdout(output):
            self.store.save(sample());self.store.load(sample().mac);self.store.list()
        self.assertEqual(output.getvalue(),'')
        self.assertTrue(self.api.returned)
        self.assertTrue(all(bytes(blob)==bytes(len(blob)) for blob in self.api.returned))
        self.assertEqual(len(self.api.freed),2)
    def test_invalid_fields_never_overwrite_saved_login(self):
        self.store.save(sample());before=dict(self.api.records)
        for change in ({'url':'http://user:secret@192.0.2.1/'},{'url':'http://8.8.8.8/'},{'url':''},
                       {'mac':'bad'},{'name':''},{'username':'bad\nuser'},{'password':''},{'password':'bad\x00pass'},
                       {'hostname':'bad.host/secret'},{'password':'é'*129}):
            with self.subTest(field=next(iter(change))),self.assertRaises(CredentialError):self.store.save(sample(**change))
            self.assertEqual(before,self.api.records)
    def test_api_failures_do_not_claim_success_or_clear_existing_record(self):
        self.store.save(sample());before=dict(self.api.records)
        for operation,call in [('write',lambda:self.store.save(sample(password='replacement'))),
                               ('read',lambda:self.store.load(sample().mac)),('list',self.store.list),
                               ('delete',lambda:self.store.forget(sample().mac))]:
            self.api.fail=operation
            with self.assertRaises(CredentialError):call()
            self.assertEqual(before,self.api.records)
        self.api.fail=None
    def test_corrupt_entry_is_not_deleted_and_cannot_expose_arbitrary_target(self):
        self.store.save(sample())
        target=PREFIX+'382b78000002';self.api.records[target]=(b'not-json-private-payload','admin')
        before=dict(self.api.records)
        self.assertEqual(len(self.store.list()),1);self.assertEqual(self.store.skipped,1)
        with self.assertRaises(CredentialError):self.store.load(sample(2).mac)
        self.assertEqual(before,self.api.records)
        data=json.loads(self.api.records[self.store.target(sample().mac)][0]);data['mac']=sample(2).mac
        self.api.records[self.store.target(sample().mac)]=(json.dumps(data).encode(),'admin')
        with self.assertRaises(CredentialError):self.store.load(sample().mac)
    def test_unavailable_or_empty_store_has_no_plaintext_fallback(self):
        self.assertEqual(self.store.list(),[]);self.assertIsNone(self.store.load(sample().mac))
        if os.name!='nt':
            with self.assertRaises(CredentialError):PlugStore()
        with self.assertRaises(CredentialError):PlugStore(prefix='*',api=self.api)
    @unittest.skipUnless(os.name=='nt','Native Windows Credential Manager; no external CI for local-only work')
    def test_native_restart_replace_and_scoped_forget(self):
        prefix='porcuswine/wion2wemo/test-'+uuid.uuid4().hex+'/plug/'
        store=PlugStore(prefix)
        self.addCleanup(lambda:store.forget(sample().mac));self.addCleanup(lambda:store.forget(sample(2).mac))
        self.assertEqual(store.list(),[])
        store.save(sample());store.save(sample(2))
        restarted=PlugStore(prefix)
        self.assertEqual(restarted.load(sample().mac),sample())
        self.assertEqual(len(restarted.list()),2)
        restarted.save(sample(password='updated-synthetic-password'))
        self.assertEqual(restarted.load(sample().mac).password,'updated-synthetic-password')
        restarted.forget(sample().mac)
        self.assertEqual(restarted.load(sample(2).mac),sample(2))
