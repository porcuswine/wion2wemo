"""No-network regression checks for GUI identity, handoff and restart safety."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import gui_backend as g
import wion_flash as w
from test_wion_flash import bridge, final


class TestGUIBackend(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)/'kit';self.directory.mkdir(mode=0o700)
        images={}
        for name,data in [('bridge-user1.bin',bridge(1)),('bridge-user2.bin',bridge(2)),('tasmota.bin',final())]:
            (self.directory/name).write_bytes(data);images[name]={'sha256':w.digest(data)}
        self.profile={'schema':1,'model':'RC-031W','mac':'38:2b:78:00:00:01','stock_mac':'3a:2b:78:00:00:01',
                      'stock_firmware':'1.6.3','stock_identity':'ECO-78000001','stock_host':'192.168.4.1',
                      'target_host':'pending.invalid','deployment_allowed':True,'images':images}
        w.private_json(self.directory/'profile-private.json',self.profile)
        self.session=g.Session(lambda text:None)
        self.second=Path(self.temp.name)/'second/after-loader.bin'

    def test_loader_requires_empty_and_finish_requires_loader(self):
        self.session.load(self.directory)
        with patch.object(w,'main') as main:
            with self.assertRaises(w.Rejected):self.session.install_loader(self.second,False)
            with self.assertRaises(w.Rejected):self.session.finish('192.0.2.20',self.second,True)
            main.assert_not_called()

    def test_loader_and_finish_use_checked_commands_in_order(self):
        self.session.load(self.directory)
        with patch.object(w,'main',return_value=0) as main:
            self.session.install_loader(self.second,True)
            self.assertEqual(self.session.phase,'loader')
            self.session.finish('192.0.2.20',self.second,True)
            self.assertEqual(self.session.phase,'done')
            self.assertEqual([c.args[0][0] for c in main.call_args_list],['convert','resume'])
            self.assertIn('--loader-only',main.call_args_list[0].args[0])
            self.assertEqual(json.loads((self.directory/'profile-private.json').read_text())['target_host'],'192.0.2.20')

    def test_failed_loader_is_not_retried_after_restart(self):
        self.session.load(self.directory)
        with patch.object(w,'main',side_effect=w.Rejected('test stop')):
            with self.assertRaises(w.Rejected):self.session.install_loader(self.second,True)
        resumed=g.Session();resumed.load(self.directory)
        self.assertEqual(resumed.phase,'loader')
        with patch.object(w,'main') as main:
            with self.assertRaises(w.Rejected):resumed.install_loader(self.second,True)
            main.assert_not_called()

    def test_committed_session_can_only_verify(self):
        w.private_json(self.directory/'journal-example.json',[{'phase':'commit_requested'}])
        self.session.load(self.directory)
        with patch.object(w,'main') as main,patch.object(w,'verify_tasmota') as verify:
            self.session.finish('192.0.2.20',self.second,True)
            main.assert_not_called();verify.assert_called_once()

    def test_identity_and_password_mismatch_never_build(self):
        self.session.identity={'identity':'ECO-78000001','mac':'3a:2b:78:00:00:01'}
        self.session.phase='identified'
        with patch.object(g,'build_windows') as build:
            with self.assertRaises(w.Rejected):self.session.build(self.directory,'38:2b:78:00:00:02','test','example-pass','example-pass')
            with self.assertRaises(w.Rejected):self.session.build(self.directory,'38:2b:78:00:00:01','test','example-pass','different-pass')
            build.assert_not_called()

    def test_unsupported_live_version_never_advances(self):
        with patch.object(w,'discover',return_value=('192.168.4.1',b'',{'firmware':'9.9.9'})):
            with self.assertRaises(w.Rejected):self.session.identify('192.168.4.1','RC-031W')
        self.assertEqual(self.session.phase,'new')

    def test_windows_build_password_is_stdin_only(self):
        from types import SimpleNamespace
        kit=Path(self.temp.name)/'new-kit'
        result=[SimpleNamespace(returncode=0,stdout='WION_BUILT_KIT=/home/test/private-kit\n'),SimpleNamespace(returncode=0)]
        with patch.object(g.os,'name','nt'),patch.object(g,'asset_directory',return_value=self.directory),patch.object(g,'private_directory'),patch.object(g,'wsl_path',return_value='/mnt/c/example'), \
             patch.object(g.subprocess,'run',side_effect=result) as run,patch.object(w,'load_package'):
            request={'password':'example-secret-only-in-stdin'}
            g.build_windows(request,kit,lambda text:None)
            for call in run.call_args_list:self.assertNotIn(request['password'],str(call.args))
            self.assertEqual(json.loads(run.call_args_list[0].kwargs['input']),request)

    def test_cli_start_attempt_prevents_another_factory_upload(self):
        w.private_json(self.directory/'journal-cli.json',[{'phase':'start_requested'}])
        self.session.load(self.directory)
        self.assertEqual(self.session.phase,'loader')
        with patch.object(w,'main') as main:
            with self.assertRaises(w.Rejected):self.session.install_loader(self.second,True)
            main.assert_not_called()
