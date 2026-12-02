"""Windows UDP ICMP handling; never contacts a plug or retries firmware writes."""
import os
import socket
import unittest
from unittest.mock import Mock, patch
import udp_transport as transport
import factory_network as network
import wion_flash as w


class TestUDPTransport(unittest.TestCase):
    def test_windows_setting_is_applied_to_factory_udp_socket(self):
        sock=Mock()
        with patch.object(transport.os,'name','nt'),patch.object(transport,'_disable_port_unreachable') as native,patch.object(network.socket,'socket',return_value=sock):
            self.assertIs(network.udp_socket('192.0.2.10',1),sock)
        native.assert_called_once_with(sock)

    def test_posix_does_not_apply_windows_ioctl(self):
        sock=Mock()
        with patch.object(transport.os,'name','posix'):
            self.assertIs(transport.configure_udp(sock),sock)
        sock.ioctl.assert_not_called()

    def test_error_number_is_visible_without_private_exception_text(self):
        error=ConnectionResetError('credential-bearing private URL must not appear');error.winerror=10054
        self.assertIn('Windows error 10054',transport.safe_error(error))
        self.assertNotIn('private URL',transport.safe_error(error))

    def test_tcp_reset_still_stops_without_upload_retry(self):
        import struct
        from unittest.mock import MagicMock
        udp=MagicMock();udp.__enter__.return_value=udp
        def reply(size):
            data=bytearray(udp.sendto.call_args.args[0][:128]);struct.pack_into('<H',data,4,1932)
            return bytes(data),('192.0.2.10',80)
        udp.recvfrom.side_effect=reply
        with patch.object(w,'configure_udp'),patch.object(w.socket,'socket',return_value=udp),patch.object(w.socket,'create_connection',side_effect=ConnectionResetError) as tcp:
            with self.assertRaises(ConnectionResetError):w.stock_upload('192.0.2.10',bytes(408),{1:b'one',2:b'two'},lambda *a,**kw:None)
        self.assertEqual(udp.sendto.call_count,1);tcp.assert_called_once()

    @unittest.skipUnless(os.name=='nt','Native Winsock loopback test')
    def test_native_windows_closed_udp_port_does_not_break_receiving(self):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as closed:
            closed.bind(('127.0.0.1',0));unused=closed.getsockname()
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sender, socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
            transport.configure_udp(sender);sender.bind(('127.0.0.1',0));sender.settimeout(.25)
            sender.sendto(b'probe',unused)
            with self.assertRaises(socket.timeout):sender.recvfrom(128)
            peer.bind(('127.0.0.1',0));peer.sendto(b'valid reply',sender.getsockname())
            self.assertEqual(sender.recvfrom(128)[0],b'valid reply')
