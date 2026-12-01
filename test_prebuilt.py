"""Real bundled image personalization and failure-before-write checks."""
import binascii
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import prebuilt as p
import wion_flash as w


class TestPrebuilt(unittest.TestCase):
    def request(self,**changes):
        return dict({'model':'RC-031W','mac':'38:2b:78:00:00:01','stock_mac':'3a:2b:78:00:00:01','stock_identity':'ECO-78000001',
                     'stock_host':'192.168.4.1','ssid':'Test Wi-Fi','password':'example-password','plug_name':'Desk Lamp'},**changes)

    def test_config_boundaries_utf8_crc_and_unique_keys(self):
        request=self.request(ssid='S'*32,password='p'*63,plug_name='é'*15,model='SP-048W')
        config,values=p.configuration(request,'a'*32,'b'*32,'c'*32)
        self.assertEqual(len(config),332);self.assertEqual(config[34],2)
        self.assertEqual(p.validate_configuration(config)['friendly'],'é'*15)
        bad=bytearray(config);bad[40]^=1
        with self.assertRaises(w.Rejected):p.validate_configuration(bytes(bad))
        with self.assertRaises(w.Rejected):p.configuration(self.request(ssid='x\0y'),'a'*32,'b'*32,'c'*32)

    def test_real_images_personalize_without_any_subprocess_or_socket(self):
        with tempfile.TemporaryDirectory() as root,patch('subprocess.run',wraps=subprocess.run) as commands:
            kit=Path(root)/'kit';p.create_kit(self.request(),kit,lambda text:None)
            _,profile,images=w.load_package(kit)
            self.assertEqual(profile['plug_name'],'Desk Lamp');self.assertEqual(profile['hostname'],'desk-lamp-000001')
            configs=[data[data.index(p.MAGIC):data.index(p.MAGIC)+p.SIZE] for data in images.values()]
            self.assertTrue(all(c==configs[0] for c in configs))
            values=p.validate_configuration(configs[0]);self.assertEqual(values['ssid'],'Test Wi-Fi');self.assertEqual(values['key'],profile['bridge_key'])
            allowed={'whoami.exe','powershell.exe','icacls.exe'}
            self.assertTrue(all(str(call.args[0][0]).lower() in allowed for call in commands.call_args_list))

    def test_template_corruption_and_already_personalized_rejected(self):
        _,templates=p.check_templates();name='bridge-user1.bin';config,_=p.configuration(self.request(),'a'*32,'b'*32,'c'*32)
        content=p.personalize(templates[name],config,name)
        with self.assertRaises(w.Rejected):p.personalize(content,config,name)
        bad=bytearray(templates[name]);bad[-10]^=1
        with self.assertRaises(w.Rejected):p.personalize(bytes(bad),config,name)

    def test_both_models_and_friendly_punctuation_keep_all_integrity_checks(self):
        _,templates=p.check_templates()
        for model in ('RC-031W','SP-048W'):
            config,_=p.configuration(self.request(model=model,plug_name='Dad\'s "Lamp"'),'a'*32,'b'*32,'c'*32)
            for name,data in templates.items():
                result=p.personalize(data,config,name)
                if name=='tasmota.bin':w.validate_final(result)
                else:w.validate_bridge(result,int(name[11]))

    def test_different_devices_get_different_authentication_keys(self):
        with tempfile.TemporaryDirectory() as root:
            profiles=[]
            for index in range(2):
                kit=Path(root)/str(index);p.create_kit(self.request(),kit,lambda text:None);profiles.append(w.load_package(kit)[1])
            self.assertNotEqual(profiles[0]['bridge_key'],profiles[1]['bridge_key'])
            self.assertNotEqual(profiles[0]['web_password'],profiles[1]['web_password'])
