"""Windows UDP discovery must not treat ICMP port-unreachable as a stream reset."""
import os
import socket


def configure_udp(sock):
    if os.name == 'nt':
        sock.ioctl(socket.SIO_UDP_CONNRESET, False)
    return sock


def safe_error(error):
    code = getattr(error, 'winerror', None)
    label = type(error).__name__
    if isinstance(code, int):
        label += ' (Windows error '+str(code)+')'
    return label+'; inspect the private kit and journal. No automatic retry.'
