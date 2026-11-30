"""End-to-end orchestration tests with mocked radio, builder and flasher."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import auto_setup as a
import wion_flash as w


class TestAutomaticSetup(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.kit=Path(self.temp.name)/'kit';self.second=Path(self.temp.name)/'separate/backup.bin'
        self.events=[];self.radio=Mock();self.radio.snapshot.return_value={'profile':'original','ssid':'Original'}
        self.radio.factory_link.return_value=('192.168.4.20',1);self.radio.lan_link.return_value=('192.0.2.10','255.255.255.0',1)
        self.radio.connect.side_effect=lambda ssid,password=None:self.events.append('join '+ssid)
        self.radio.restore.side_effect=lambda original:self.events.append('restore computer')
        self.radio.close.side_effect=lambda:self.events.append('close radio')
        self.device={'interface_guid':bytes(16).hex(),'factory_ssid':'ECO-78000001','station_mac':'38:2b:78:00:00:01',
                     'info':{'mac':'3a:2b:78:00:00:01','identity':'ECO-78000001','firmware':'1.6.3'}}
        self.profile={'mac':self.device['station_mac'],'bridge_key':'synthetic-key'}
        self.session=Mock();self.session.phase='new'
        def build(*args,**kwargs):
            self.events.append('build');self.kit.mkdir(mode=0o700);w.private_json(self.kit/'profile-private.json',self.profile)
        self.session.build.side_effect=build;self.session.load.return_value=self.profile
        self.session.install_loader.side_effect=lambda *args:self.events.append('loader')
        def finish(*args,**kwargs):self.events.append('finish');self.session.phase='done'
        self.session.finish.side_effect=finish
        self.workflow=a.AutomaticSetup(self.device,lambda text:None,wifi_factory=lambda guid:self.radio,
            session_factory=lambda progress:self.session,preflight=lambda:self.events.append('preflight'))

    def test_all_connections_provisioning_build_and_flash_are_orchestrated(self):
        with patch.object(a.network,'provision',side_effect=lambda *args:self.events.append('provision')) as provision, \
             patch.object(a.network,'discover',return_value=('192.0.2.20',b'',{'mac':self.device['station_mac']})), \
             patch.object(a.device_locator,'locate',return_value='192.0.2.20'):
            result=self.workflow.run('RC-031W','Target','example-password','example-password',self.kit,self.second,True,plug_name='Patio Lights')
        self.assertEqual(self.session.build.call_args.kwargs['plug_name'],'Patio Lights')
        self.assertTrue(result['verified']);self.assertTrue(result['computer_network_restored'])
        self.assertEqual(self.events,['preflight','join Target','restore computer','build','join ECO-78000001',
            'provision','join Target','loader','finish','restore computer','close radio'])
        self.session.finish.assert_called_once();self.assertTrue(callable(self.session.finish.call_args.kwargs['final_locator']))

    def test_provisioning_failure_never_flashes_and_restores_computer(self):
        with patch.object(a.network,'provision',side_effect=w.Rejected('test network failure')):
            with self.assertRaises(w.Rejected):self.workflow.run('RC-031W','Target','example-password','example-password',self.kit,self.second,True)
        self.session.install_loader.assert_not_called();self.assertEqual(self.events[-2:],['restore computer','close radio'])

    def test_wrong_password_confirmation_never_changes_network(self):
        with self.assertRaises(w.Rejected):self.workflow.run('RC-031W','Target','example-password','different-password',self.kit,self.second,True)
        self.assertEqual(self.events,[])

    def test_wrong_station_after_provisioning_never_flashes(self):
        with patch.object(a.network,'provision'),patch.object(a.network,'discover',return_value=('192.0.2.20',b'',{'mac':'38:2b:78:00:00:02'})):
            with self.assertRaises(w.Rejected):self.workflow.run('RC-031W','Target','example-password','example-password',self.kit,self.second,True)
        self.session.install_loader.assert_not_called()

    def test_starting_on_factory_wifi_builds_on_target_and_does_not_restore_a_vanished_hotspot(self):
        self.radio.snapshot.side_effect=[{'profile':'factory','ssid':'ECO-78000001'},{'profile':'target','ssid':'Target'}]
        with patch.object(a.network,'provision'),patch.object(a.network,'discover',return_value=('192.0.2.20',b'',{'mac':self.device['station_mac']})), \
             patch.object(a.device_locator,'locate',return_value='192.0.2.20'):
            self.workflow.run('RC-031W','Target','example-password','example-password',self.kit,self.second,True)
        self.assertTrue(all(call.args[0]['ssid']=='Target' for call in self.radio.restore.call_args_list))
