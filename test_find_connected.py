"""Connected-stock discovery/recovery without factory-hotspot or firmware retries."""
import unittest
from unittest.mock import Mock,patch
import auto_setup as a
import wion_flash as w
import test_auto_setup


class TestFindConnected(unittest.TestCase):
    def radio(self):
        r=Mock();r.scan.return_value=[];r.snapshot.return_value={'profile':'original','ssid':'Original'}
        r.lan_link.return_value=('192.0.2.10','255.255.255.0',1);r.guid=bytes(16);r.description='test'
        return r

    def test_search_target_and_restore_original_network(self):
        radio=self.radio();info={'mac':'38:2b:78:00:00:01','identity':'ECO-78000001','firmware':'1.6.3'}
        with patch.object(a.network,'discover_all',return_value=[{'host':'192.0.2.20','info':info}]):
            result=a.find_factory(wifi_factory=lambda:radio,target_ssid='Target',password='example-password')
        self.assertEqual(result['mode'],'lan');self.assertEqual(result['lan_ssid'],'Target')
        radio.connect.assert_called_once_with('Target','example-password');radio.restore.assert_called_once_with(radio.snapshot.return_value)

    def test_multiple_connected_plugs_require_selection(self):
        radio=self.radio();devices=[{'host':'192.0.2.'+str(i),'info':{'mac':'38:2b:78:00:00:0'+str(i),'identity':'ECO-7800000'+str(i),'firmware':'1.6.3'}} for i in (1,2)]
        with patch.object(a.network,'discover_all',return_value=devices):
            result=a.find_factory(wifi_factory=lambda:radio,target_ssid='Target',password='example-password')
        self.assertTrue(result['needs_selection']);self.assertEqual(len(result['choices']),2)

    def test_missing_password_does_not_connect_or_write(self):
        radio=self.radio()
        with self.assertRaises(w.Rejected):a.find_factory(wifi_factory=lambda:radio,target_ssid='Target')
        radio.connect.assert_not_called();radio.close.assert_called_once()

    def test_no_plugs_restores_computer(self):
        radio=self.radio()
        with patch.object(a.network,'discover_all',return_value=[]):
            with self.assertRaises(w.Rejected):a.find_factory(wifi_factory=lambda:radio,target_ssid='Target',password='example-password')
        radio.restore.assert_called_once()


class TestConnectedConversion(unittest.TestCase):
    def test_connected_path_skips_hotspot_and_settings_write(self):
        f=test_auto_setup.TestAutomaticSetup();f.setUp()
        try:
            f.device.update({'mode':'lan','lan_ssid':'Target','stock_host':'192.0.2.20'})
            info={'mac':f.device['station_mac'],'identity':f.device['factory_ssid'],'firmware':'1.6.3'}
            with patch.object(a.network,'discover',return_value=('192.0.2.20',b'',info)),patch.object(a.network,'provision') as provision,patch.object(a.device_locator,'locate',return_value='192.0.2.20'):
                result=f.workflow.run('SP-048W','Target','example-password','example-password',f.kit,f.second,True)
            self.assertTrue(result['verified']);provision.assert_not_called();f.radio.factory_link.assert_not_called()
            self.assertEqual(f.session.stock_host,'192.0.2.20')
        finally:f.doCleanups()


class TestConnectedPacketScan(unittest.TestCase):
    def test_scan_filters_identity_firmware_and_address_without_settings_commands(self):
        import struct,socket,itertools
        from unittest.mock import MagicMock
        import factory_network as network
        def packet(mac='38:2b:78:00:00:01',identity='ECO-78000001',version='1.6.3'):
            data=bytearray(struct.calcsize(w.DISCOVERY));data[4:10]=version.encode().ljust(6,b'\0')
            data[10:42]=identity.encode().ljust(32,b'\0');data[-40:-22]=mac.encode().ljust(18,b'\0');data[-22:-4]=b'192.0.2.20'.ljust(18,b'\0')
            return bytes(data)
        replies=[(packet(),('192.0.2.20',25)),(packet(version='9.9.9'),('192.0.2.21',25)),
                 (packet(mac='38:2b:78:00:00:02'),('192.0.2.22',25)),(packet(),('8.8.8.8',25))]
        sock=MagicMock();sock.__enter__.return_value=sock
        def receive(_):
            if replies:return replies.pop(0)
            raise socket.timeout()
        sock.recvfrom.side_effect=receive;clock=itertools.count(0,.01)
        with patch.object(network,'udp_socket',return_value=sock),patch.object(network.time,'monotonic',side_effect=lambda:next(clock)):
            found=network.discover_all('192.0.2.10',1,'192.0.2.255',timeout=1)
        self.assertEqual([x['host'] for x in found],['192.0.2.20'])
        self.assertTrue(all(call.args[1][1] in (25,5888) and call.args[0][:4]==bytes(4) for call in sock.sendto.call_args_list))
