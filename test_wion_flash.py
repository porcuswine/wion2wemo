"""Offline corruption, identity, backup and no-write regression checks."""
import binascii
import contextlib
import io
import json
from pathlib import Path
import socket
import struct
import tempfile
import unittest
from unittest.mock import patch
import wion_flash as w


def e9():
    image=bytearray(64)
    image[:4]=bytes([0xE9,1,3,0x20])
    struct.pack_into('<II',image,8,0x40100000,32)
    image[63]=0xEF
    return image


def final(offset=0x1010):
    image=bytearray(0x3000)
    image[:64]=e9()
    image[0x1000:0x1040]=e9()
    crc=w.crc8266(image)
    struct.pack_into('<II',image,offset,len(image),crc)
    return bytes(image)


def bridge(bank):
    data=bytearray(32)
    data[:4]=bytes([0xEA,4,0,bank])
    struct.pack_into('<II',data,8,0,16)
    data+=e9()
    crc=binascii.crc32(data)&0xFFFFFFFF
    crc=crc^0xFFFFFFFF if crc&0x80000000 else crc+1
    return bytes(data)+struct.pack('<I',crc)


class TestConverter(unittest.TestCase):
    def test_full_image_crc_and_application_xor(self):
        w.validate_final(final())
        corrupt=bytearray(final());corrupt[-1]^=1
        with self.assertRaises(w.Rejected):w.validate_final(corrupt)

    def test_tasmota_boot_padding_crc(self):
        w.validate_final(final(0xFF8))

    def test_oversize_and_application_only_rejected(self):
        for data in [bytes(w.LIMIT+1),bytes(e9())]:
            with self.assertRaises(w.Rejected):w.validate_final(data)

    def test_wrong_flash_mode_rejected(self):
        data=bytearray(final());data[2]=0
        with self.assertRaises(w.Rejected):w.validate_final(data)

    def test_loader_banks_and_corruption(self):
        for bank in [1,2]:
            data=bridge(bank);w.validate_bridge(data,bank)
            with self.assertRaises(w.Rejected):w.validate_bridge(data,3-bank)
            corrupt=bytearray(data);corrupt[-1]^=1
            with self.assertRaises(w.Rejected):w.validate_bridge(corrupt,bank)

    def test_discovery_rejects_truncation_and_extracts_station_mac(self):
        data=bytearray(struct.calcsize(w.DISCOVERY));data[4:10]=b'1.6.3\0'
        data[10:42]=b'ECO-78000001'.ljust(32,b'\0')
        data[-40:-22]=b'38:2b:78:00:00:01\0'
        data[-22:-4]=b'192.0.2.10'.ljust(18,b'\0')
        self.assertEqual(w.parse_discovery(data)['mac'],'38:2b:78:00:00:01')
        with self.assertRaises(w.Rejected):w.parse_discovery(data[:-1])

    def test_factory_ap_mac_is_reported_separately(self):
        data=bytearray(struct.calcsize(w.DISCOVERY));data[4:10]=b'1.6.3\0'
        data[10:42]=b'ECO-78000002'.ljust(32,b'\0')
        data[-40:-22]=b'3a:2b:78:00:00:02\0'
        data[-22:-4]=b'192.168.4.1'.ljust(18,b'\0')
        result=w.parse_discovery(data)
        self.assertEqual(result['mac'],'3a:2b:78:00:00:02')
        self.assertEqual(result['station_mac_candidate'],'38:2b:78:00:00:02')

    def test_loader_only_pauses_before_destination_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            directory=Path(folder);images={}
            for name,data in [('bridge-user1.bin',bridge(1)),('bridge-user2.bin',bridge(2)),
                              ('tasmota.bin',final())]:
                (directory/name).write_bytes(data);images[name]={'sha256':w.digest(data)}
            w.private_json(directory/'profile-private.json',{'schema':1,'model':'RC-031W',
                'mac':'38:2b:78:00:00:02','stock_mac':'3a:2b:78:00:00:02',
                'stock_firmware':'1.6.3','stock_host':'192.168.4.1','stock_identity':'ECO-78000002',
                'deployment_allowed':True,'target_host':'192.0.2.20','images':images})
            live={'mac':'3a:2b:78:00:00:02','firmware':'1.6.3','identity':'ECO-78000002'}
            arguments=['convert','--package',folder,'--backup',folder+'/one.bin',
                       '--second-backup',folder+'/two.bin','--write','--outlets-empty','--loader-only']
            with patch.object(w,'discover',return_value=('192.168.4.1',bytes(408),live)),\
                 patch.object(w,'stock_upload',return_value=1) as upload,\
                 patch.object(w,'finish') as finish,contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(w.main(arguments),0)
                upload.assert_called_once();finish.assert_not_called()
            with patch.object(w,'discover',return_value=('192.168.4.1',bytes(408),{**live,'mac':'38:2b:78:00:00:02'})),\
                 patch.object(w,'stock_upload') as upload,contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(w.Rejected):w.main(arguments)
                upload.assert_not_called()

    def test_start_ack_requires_correlation(self):
        packet=w.start_packet(bytes(408),1,100)
        reply=bytearray(packet[:128]);struct.pack_into('<H',reply,4,1932)
        self.assertEqual(w.start_ack(reply,packet),1932)
        reply[124]^=1
        with self.assertRaises(w.Rejected):w.start_ack(reply,packet)

    def test_ambiguous_start_never_opens_tcp_or_retries(self):
        fake=unittest.mock.MagicMock()
        fake.__enter__.return_value=fake
        fake.recvfrom.side_effect=socket.timeout
        with patch.object(w,'configure_udp'),patch.object(w.socket,'socket',return_value=fake),\
             patch.object(w.socket,'create_connection') as tcp,\
             patch.object(w.time,'monotonic',side_effect=[0,1,7]):
            with self.assertRaises(w.Rejected):
                w.stock_upload('192.0.2.10',bytes(408),{1:b'a',2:b'b'},lambda *a,**k:None)
            tcp.assert_not_called()
            self.assertEqual(fake.sendto.call_count,1)

    def test_stale_bank_rejection_is_ignored_before_matching_acceptance(self):
        queue=[];udp=unittest.mock.MagicMock();udp.__enter__.return_value=udp
        def send(packet,peer):
            reply=bytearray(packet[:128])
            marker=1 if packet[128]==1 else 1932
            struct.pack_into('<H',reply,4,marker)
            queue.append((bytes(reply),(peer[0],80)))
            if marker==1:queue.append((bytes(reply),(peer[0],80)))
        udp.sendto.side_effect=send;udp.recvfrom.side_effect=lambda size:queue.pop(0)
        tcp=unittest.mock.MagicMock();tcp.__enter__.return_value=tcp
        completed=bytearray(128);struct.pack_into('<IH',completed,0,328195,0)
        tcp.recv.return_value=bytes(completed)
        phases=[]
        with patch.object(w,'configure_udp'),patch.object(w.socket,'socket',return_value=udp),\
             patch.object(w.socket,'create_connection',return_value=tcp):
            self.assertEqual(w.stock_upload('192.168.4.1',bytes(408),{1:b'one',2:b'two'},
                lambda phase,**kw:phases.append(phase)),1)
        self.assertEqual(udp.sendto.call_count,2)
        tcp.sendall.assert_called_once_with(b'one')
        self.assertEqual(phases.count('ignored_uncorrelated_start_reply'),1)

    def test_only_uncorrelated_replies_end_without_payload(self):
        udp=unittest.mock.MagicMock();udp.__enter__.return_value=udp
        udp.recvfrom.side_effect=[(bytes(128),('192.168.4.1',80)),socket.timeout]
        with patch.object(w,'configure_udp'),patch.object(w.socket,'socket',return_value=udp),\
             patch.object(w.socket,'create_connection') as tcp,\
             patch.object(w.time,'monotonic',side_effect=[0,1,2,7]):
            with self.assertRaises(w.Rejected):
                w.stock_upload('192.168.4.1',bytes(408),{1:b'one',2:b'two'},lambda *a,**kw:None)
            tcp.assert_not_called();self.assertEqual(udp.sendto.call_count,1)

    def test_loader_identity_and_layout_gate(self):
        info={'bridge':'wion-20261128-v1','station_mac':'38:2b:78:00:00:01',
              'chip':'ESP8266EX','flash_bytes':w.FLASH,'active_base':0x1000,'stage_base':0x81000}
        w.check_bridge(info,'38:2b:78:00:00:01')
        for changes in [{'station_mac':'00:00:00:00:00:00'},{'flash_bytes':2*w.FLASH},
                        {'stage_base':0x1000},{'chip':'ESP8285'}]:
            with self.assertRaises(w.Rejected):w.check_bridge({**info,**changes},'38:2b:78:00:00:01')

    def test_two_backups_are_verified_private_and_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            a,b=Path(folder)/'one/backup.bin',Path(folder)/'two/backup.bin'
            data=bytes(w.FLASH)
            self.assertEqual(w.save_backups(data,a,b),w.digest(data))
            self.assertTrue(w.check_private(a))
            self.assertEqual(b.read_bytes(),data)
            with self.assertRaises(FileExistsError):w.save_backups(data,a,b)
            with self.assertRaises(w.Rejected):w.save_backups(data,a,a)

    def test_bad_backup_never_stages_or_commits(self):
        loader=unittest.mock.Mock()
        info={'bridge':'wion-20261128-v1','station_mac':'38:2b:78:00:00:01',
              'chip':'ESP8266EX','flash_bytes':w.FLASH,'active_base':0x1000,
              'stage_base':0x81000,'backup_complete':True,'backup_sha256':'wrong'}
        loader.info.return_value=info;loader.request.return_value=bytes(w.FLASH)
        with self.assertRaises(w.Rejected):
            w.finish(loader,{'mac':'38:2b:78:00:00:01'},{},'a','b',lambda *a,**k:None)
        self.assertEqual([c.args[0] for c in loader.request.call_args_list],['/backup'])

    def test_complete_loader_flow_saves_both_backups_before_commit(self):
        image=final();loader_image=bridge(1)
        flash=bytearray(w.FLASH);flash[0x1000:0x1000+len(loader_image)]=loader_image
        sha=w.digest(flash)
        info={'bridge':'wion-20261128-v1','station_mac':'38:2b:78:00:00:01',
              'chip':'ESP8266EX','flash_bytes':w.FLASH,'active_base':0x1000,
              'stage_base':0x81000,'backup_complete':True,'backup_sha256':sha}
        loader=unittest.mock.Mock()
        loader.info.side_effect=[info,info,{**info,'stage_ready':True,
                                    'stage_sha256':w.digest(image),'received':len(image)}]
        phases=[]
        with tempfile.TemporaryDirectory() as folder:
            a,b=Path(folder)/'first.bin',Path(folder)/'second.bin'
            def request(path,**kwargs):
                if path=='/backup':return bytes(flash)
                if path=='/stage':
                    self.assertEqual(a.read_bytes(),flash)
                    self.assertEqual(b.read_bytes(),flash)
                    self.assertEqual(kwargs['headers']['X-Image-SHA256'],w.digest(image))
                    self.assertIn(image,kwargs['data'])
                    return b'staged and verified'
                if path=='/commit':
                    self.assertEqual(kwargs['headers']['X-Backup-SHA256'],sha)
                    return b'boot committed; staged copy will run on reset'
                self.fail('Unexpected loader endpoint')
            loader.request.side_effect=request
            with patch.object(w,'verify_tasmota') as verify:
                w.finish(loader,{'mac':'38:2b:78:00:00:01'},
                         {1:loader_image,'tasmota':image},a,b,
                         lambda phase,**kwargs:phases.append(phase),bank=1)
                verify.assert_called_once()
            self.assertEqual(phases,['backup_verified','stage_verified','commit_requested',
                                     'commit_acknowledged'])

    def test_builder_refuses_private_outputs_in_git_checkout(self):
        import prepare
        with tempfile.TemporaryDirectory() as folder:
            checkout=Path(folder)/'checkout';checkout.mkdir();(checkout/'.git').mkdir()
            output=checkout/'private-kit'
            arguments=['prepare.py','--directory',str(output),'--model','RC-031W',
                       '--mac','38:2b:78:00:00:01','--stock-host','192.168.4.1',
                       '--target-host','pending.invalid','--ssid','test-only']
            with patch.object(prepare,'__file__',str(checkout/'prepare.py')),\
                 patch.object(prepare.sys,'argv',arguments),\
                 patch.object(prepare.getpass,'getpass',return_value='placeholder-pass'),\
                 patch.object(prepare.subprocess,'run',side_effect=AssertionError('No subprocess permitted')):
                with self.assertRaisesRegex(w.Rejected,'outside the Git checkout'):prepare.main()
            self.assertFalse(output.exists())

    def test_dry_run_has_no_network(self):
        with tempfile.TemporaryDirectory() as folder:
            directory=Path(folder);images={}
            for name,data in [('bridge-user1.bin',bridge(1)),('bridge-user2.bin',bridge(2)),
                              ('tasmota.bin',final())]:
                (directory/name).write_bytes(data);images[name]={'sha256':w.digest(data)}
            w.private_json(directory/'profile-private.json',{'schema':1,'model':'RC-031W',
                'mac':'38:2b:78:00:00:01','stock_firmware':'1.6.3',
                'target_host':'192.0.2.10','images':images})
            with patch.object(w.socket,'socket') as network,contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(w.main(['convert','--package',folder,'--backup','a',
                                         '--second-backup','b']),0)
                network.assert_not_called()


if __name__=='__main__':unittest.main()
