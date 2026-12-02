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

    def test_verify_only_recovery_persists_final_address_without_firmware(self):
        w.private_json(self.directory/'journal-example.json',[{'phase':'commit_requested'}])
        self.session.load(self.directory)
        def verify(profile,journal):
            profile['target_host']='192.0.2.21'
        with patch.object(w,'main') as main,patch.object(w,'verify_tasmota',side_effect=verify):
            self.session.finish('192.0.2.20',self.second,True)
            main.assert_not_called()
        profile=json.loads((self.directory/'profile-private.json').read_text())
        self.assertEqual(profile['target_host'],'192.0.2.21')
        events=[e for p in self.directory.glob('journal-*.json') for e in json.loads(p.read_text())]
        verified=[e for e in events if e['phase']=='tasmota_verified']
        self.assertEqual(len(verified),1)
        self.assertEqual(verified[0]['ip'],'192.0.2.21')
        self.assertTrue(verified[0]['time'])

    def test_identity_and_password_mismatch_never_build(self):
        self.session.identity={'identity':'ECO-78000001','mac':'3a:2b:78:00:00:01'}
        self.session.phase='identified'
        with patch.object(g.prebuilt,'create_kit') as build:
            with self.assertRaises(w.Rejected):self.session.build(self.directory,'38:2b:78:00:00:02','test','example-pass','example-pass')
            with self.assertRaises(w.Rejected):self.session.build(self.directory,'38:2b:78:00:00:01','test','example-pass','different-pass')
            build.assert_not_called()

    def test_unsupported_live_version_never_advances(self):
        with patch.object(w,'discover',return_value=('192.168.4.1',b'',{'firmware':'9.9.9'})):
            with self.assertRaises(w.Rejected):self.session.identify('192.168.4.1','RC-031W')
        self.assertEqual(self.session.phase,'new')

    def test_cli_start_attempt_prevents_another_factory_upload(self):
        w.private_json(self.directory/'journal-cli.json',[{'phase':'start_requested'}])
        self.session.load(self.directory)
        self.assertEqual(self.session.phase,'loader')
        with patch.object(w,'main') as main:
            with self.assertRaises(w.Rejected):self.session.install_loader(self.second,True)
            main.assert_not_called()

    def test_checked_factory_address_recovers_pre_start_mismatch_without_firmware(self):
        w.private_json(self.directory/'gui-state.json',{'factory_write_attempted':True})
        self.session.load(self.directory)
        info={'firmware':'1.6.3','identity':'ECO-78000001','mac':self.profile['mac'],'reported_ip':'192.0.2.20'}
        before={p.name:p.read_bytes() for p in self.directory.glob('*.bin')}
        with patch.object(w,'discover',return_value=('192.0.2.20',b'',info)),patch.object(w,'main') as main:
            profile=self.session.check_factory_address('192.0.2.20')
            main.assert_not_called()
        self.assertEqual(profile['stock_host'],'192.0.2.20');self.assertEqual(profile['stock_mac'],self.profile['mac'])
        self.assertEqual(self.session.phase,'ready')
        self.assertFalse(json.loads((self.directory/'gui-state.json').read_text())['factory_write_attempted'])
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.directory.glob('*.bin')})
        self.assertEqual(len(list(self.directory.glob('factory-address-check-*.json'))),1)

    def test_factory_address_recovery_rejects_changed_identity_mac_or_version(self):
        self.session.load(self.directory)
        original=(self.directory/'profile-private.json').read_bytes()
        good={'firmware':'1.6.3','identity':'ECO-78000001','mac':self.profile['mac']}
        for field,value in [('firmware','1.6.4'),('identity','ECO-78000002'),('mac','38:2b:78:00:00:02')]:
            with self.subTest(field=field),patch.object(w,'discover',return_value=('192.0.2.20',b'',{**good,field:value})):
                with self.assertRaises(w.Rejected):self.session.check_factory_address('192.0.2.20')
                self.assertEqual((self.directory/'profile-private.json').read_bytes(),original)

    def test_factory_address_recovery_never_clears_start_commit_or_unknown_history(self):
        self.session.load(self.directory)
        for phase in ('start_requested','loader_upload_started','commit_requested','future_unknown_phase'):
            w.private_json(self.directory/'journal-test.json',[{'phase':phase}])
            with self.subTest(phase=phase),patch.object(w,'discover') as discover:
                with self.assertRaises(w.Rejected):self.session.check_factory_address('192.0.2.20')
                discover.assert_not_called()

    def test_verified_only_journal_is_retained_by_stock_check(self):
        w.private_json(self.directory/'journal-test.json',[{'phase':'factory_verified'}])
        self.session.load(self.directory)
        before=(self.directory/'journal-test.json').read_bytes()
        info={'firmware':'1.6.3','identity':'ECO-78000001','mac':self.profile['stock_mac']}
        with patch.object(w,'discover',return_value=('192.168.4.1',b'',info)):
            self.session.check_factory_address('192.168.4.1')
        self.assertEqual((self.directory/'journal-test.json').read_bytes(),before)
