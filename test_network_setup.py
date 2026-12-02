"""Network provisioning/discovery tests with synthetic data; no network changes."""
import ctypes
import hashlib
import hmac
import json
import os
import struct
import unittest
from unittest.mock import patch,MagicMock
import device_locator as locator
import factory_network as network
import windows_wifi as wifi


class TestNetworkSetup(unittest.TestCase):
    def test_stock_wifi_update_preserves_every_other_byte(self):
        original=bytes(i%256 for i in range(364));new=network.wifi_body(original,'Example WiFi','example-password')
        self.assertEqual(new[:116],original[:116]);self.assertEqual(new[244:],original[244:])
        self.assertEqual(new[116:180],b'Example WiFi'.ljust(64,b'\0'))
        self.assertEqual(new[180:244],b'example-password'.ljust(64,b'\0'))

    def test_stock_settings_write_is_once_and_never_a_firmware_command(self):
        identity='ECO-78000001';raw=bytearray(408);raw[4:10]=b'1.6.3\0';raw[10:42]=identity.encode().ljust(32,b'\0')
        sock=MagicMock();sock.__enter__.return_value=sock
        def reply(size):
            request=sock.sendto.call_args.args[0];body=bytearray(364)
            for dst,src,n in ((0,10,6),(6,16,32),(70,80,32)):body[dst:dst+n]=request[src:src+n]
            response=bytearray(request+body);struct.pack_into('<H',response,8,364)
            return bytes(response),('192.168.4.1',80)
        sock.recvfrom.side_effect=reply
        with patch.object(network,'discover',return_value=('192.168.4.1',bytes(raw),{})),patch.object(network,'udp_socket',return_value=sock):
            result=network.provision('192.168.4.20',1,identity,'Example','example-password')
        commands=[struct.unpack_from('<I',call.args[0])[0] for call in sock.sendto.call_args_list]
        self.assertEqual(commands,[327685,327684]);self.assertEqual(result['settings_write_count'],1)
        self.assertFalse(result['firmware_commands_sent']);self.assertFalse(result['relay_commands_sent'])

    def test_only_authenticated_discovery_identifies_a_device(self):
        profile={'mac':'38:2b:78:00:00:01','bridge_key':'synthetic-discovery-key'}
        nonce='0'*32;reply={'kind':'wion-discovery-v1','nonce':nonce,'role':'loader','station_mac':profile['mac'].upper(),'ip':'192.0.2.20'}
        text='|'.join((nonce,'loader',reply['station_mac'],reply['ip'])).encode()
        reply['signature']=hmac.new(profile['bridge_key'].encode(),text,hashlib.sha256).hexdigest()
        self.assertEqual(locator.verified_reply(json.dumps(reply).encode(),'192.0.2.20',nonce,'loader',profile),'192.0.2.20')
        for changes in [{'signature':'0'*64},{'nonce':'1'*32},{'station_mac':'38:2b:78:00:00:02'},{'role':'tasmota'}]:
            self.assertIsNone(locator.verified_reply(json.dumps({**reply,**changes}).encode(),'192.0.2.20',nonce,'loader',profile))

    def test_windows_profile_escapes_input_and_uses_current_user_manual_connection(self):
        import xml.etree.ElementTree as ET
        xml=wifi.profile_xml('temporary','Example & <WiFi>','example<&password')
        root=ET.fromstring(xml);ns={'w':'http://www.microsoft.com/networking/WLAN/profile/v1'}
        self.assertEqual(root.find('.//w:keyMaterial',ns).text,'example<&password')
        self.assertEqual(root.find('w:connectionMode',ns).text,'manual')
        self.assertIsNone(ET.fromstring(wifi.profile_xml('factory','ECO-78000001')).find('.//w:keyMaterial',ns))

    @unittest.skipUnless(os.name=='nt','Windows native structure ABI')
    def test_native_windows_structure_sizes(self):
        self.assertEqual(ctypes.sizeof(wifi.GUID),16);self.assertEqual(ctypes.sizeof(wifi.Interface),532)
        self.assertEqual(ctypes.sizeof(wifi.Available),628);self.assertEqual(ctypes.sizeof(wifi.Connection),604)
        if ctypes.sizeof(ctypes.c_void_p)==8:self.assertEqual(ctypes.sizeof(wifi.Adapter),704)
