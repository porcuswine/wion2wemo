"""Stock read loss/padding/validation and pre-flash retry state; no plug traffic."""
import contextlib
import io
import itertools
import json
from pathlib import Path
import queue
import socket
import struct
import tempfile
import unittest
from unittest.mock import Mock,patch
import factory_network as n
import gui_backend as backend
import os
import wion_flash as w


class TestSettingsRead(unittest.TestCase):
    def initial(self):
        body=bytearray(364);body[:6]=b'1.6.3\0';body[6:38]=b'ECO-78000001'.ljust(32,b'\0');body[70:102]=b'fixture-id'.ljust(32,b'\0');return bytes(body)

    def response(self,sock,body=None):
        packet=bytearray(sock.sendto.call_args.args[0]+(body or self.initial()));struct.pack_into('<H',packet,8,364);return bytes(packet)

    def test_lost_first_read_is_retried_without_settings_write(self):
        sock=Mock();clock=itertools.count(0,.1)
        def receive(size):
            if sock.sendto.call_count==1:raise socket.timeout()
            return self.response(sock),('192.0.2.20',80)
        sock.recvfrom.side_effect=receive
        with patch.object(n.time,'monotonic',side_effect=lambda:next(clock)):
            _,body=n.read_settings(sock,'192.0.2.20',self.initial())
        self.assertEqual(body,self.initial());self.assertEqual(sock.sendto.call_count,2)
        self.assertTrue(all(struct.unpack_from('<I',c.args[0])[0]==327685 for c in sock.sendto.call_args_list))

    def test_null_terminated_identity_padding_is_not_data(self):
        sock=Mock()
        def receive(size):
            packet=bytearray(self.response(sock));packet[16+15:48]=b'x'*(48-31);packet[80+15:112]=b'y'*(112-95)
            return bytes(packet),('192.0.2.20',80)
        sock.recvfrom.side_effect=receive
        _,body=n.read_settings(sock,'192.0.2.20',self.initial());self.assertEqual(body,self.initial())

    def test_short_ack_does_not_hide_later_full_settings_reply(self):
        sock=Mock();count=0
        def receive(size):
            nonlocal count
            count+=1
            return (sock.sendto.call_args.args[0] if count==1 else self.response(sock)),('192.0.2.20',80)
        sock.recvfrom.side_effect=receive
        n.read_settings(sock,'192.0.2.20',self.initial());self.assertEqual(sock.sendto.call_count,1)

    def test_no_reply_is_bounded_and_error_contains_no_private_payload(self):
        sock=Mock();sock.recvfrom.side_effect=socket.timeout;clock=itertools.count(0,.5)
        with patch.object(n.time,'monotonic',side_effect=lambda:next(clock)),self.assertRaisesRegex(w.Rejected,'packets=0; rejected: none'):
            n.read_settings(sock,'192.0.2.20',self.initial())
        self.assertEqual(sock.sendto.call_count,3)

    def test_wrong_nonce_or_body_identity_never_writes_settings(self):
        for kind in ('client','body_identity'):
            sock=Mock();clock=itertools.count(0,.5)
            def receive(size):
                packet=bytearray(self.response(sock))
                if kind=='client':packet[124]^=1
                else:packet[128+70]^=1
                return bytes(packet),('192.0.2.20',80)
            sock.recvfrom.side_effect=receive
            with patch.object(n.time,'monotonic',side_effect=lambda:next(clock)),self.assertRaisesRegex(w.Rejected,kind+'='):
                n.read_settings(sock,'192.0.2.20',self.initial())
            self.assertEqual(sock.sendto.call_count,3)
            self.assertTrue(all(struct.unpack_from('<I',c.args[0])[0]==327685 for c in sock.sendto.call_args_list))


class Value:
    def __init__(self,value):self.value=value
    def get(self):return self.value
    def set(self,value):self.value=value


class TestRetryPaths(unittest.TestCase):
    def test_only_verified_prestart_history_allows_fresh_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);profile={'mac':'38:2b:78:00:00:01'}
            with patch.object(w,'load_package',return_value=(p,profile,{})):
                self.assertTrue(backend.check_preflash_retry(p,profile['mac']))
                for phase in ('start_requested','loader_upload_started','stage_verified','commit_requested','unknown'):
                    (p/'journal-fixture.json').write_text(json.dumps([{'phase':phase}]))
                    with self.assertRaises(w.Rejected):backend.check_preflash_retry(p,profile['mac'])
                (p/'journal-fixture.json').unlink();(p/'gui-state.json').write_text('{"factory_write_attempted":true}')
                with self.assertRaises(w.Rejected):backend.check_preflash_retry(p,profile['mac'])

    def test_other_device_kit_is_never_restarted(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(w,'load_package',return_value=(Path(folder),{'mac':'38:2b:78:00:00:02'},{})):
            with self.assertRaises(w.Rejected):backend.check_preflash_retry(folder,'38:2b:78:00:00:01')

    @unittest.skipUnless(os.name=='nt','Windows GUI runtime')
    def test_ui_updates_effective_paths_and_preserves_old_kit(self):
        import gui
        with tempfile.TemporaryDirectory() as folder:
            kit=Path(folder)/'old';kit.mkdir();a=gui.App.__new__(gui.App);a.default_kit=str(kit);a.default_second='prior-backup';a.auto_device={'station_mac':'38:2b:78:00:00:01'};a.events=queue.Queue();a.values={'kit':Value(str(kit)),'second':Value('prior-backup')}
            with patch.object(gui,'check_preflash_retry',return_value=True):a.prepare_retry_paths()
            self.assertTrue(kit.exists());self.assertNotEqual(a.values['kit'].get(),str(kit));self.assertEqual(a.values['kit'].get(),a.default_kit);self.assertNotEqual(a.values['second'].get(),'prior-backup')

    @unittest.skipUnless(os.name=='nt','Windows GUI runtime')
    def test_custom_existing_folder_is_preserved(self):
        import gui
        with tempfile.TemporaryDirectory() as folder:
            a=gui.App.__new__(gui.App);a.default_kit='default';a.auto_device={'station_mac':'38:2b:78:00:00:01'};a.values={'kit':Value(folder)}
            with patch.object(gui,'check_preflash_retry',return_value=True),self.assertRaisesRegex(w.Rejected,'custom kit preserved'):a.prepare_retry_paths()
            self.assertEqual(a.values['kit'].get(),folder)
