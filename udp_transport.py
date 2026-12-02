"""Windows UDP discovery must not treat ICMP port-unreachable as a stream reset."""
import os
import socket


def _disable_port_unreachable(sock):
    import ctypes as c
    ws = c.WinDLL('Ws2_32.dll')
    ioctl = ws.WSAIoctl
    ioctl.argtypes = [c.c_size_t, c.c_uint32, c.c_void_p, c.c_uint32,
                      c.c_void_p, c.c_uint32, c.POINTER(c.c_uint32), c.c_void_p, c.c_void_p]
    ioctl.restype = c.c_int
    ws.WSAGetLastError.restype = c.c_int
    enabled = c.c_int32(0)
    returned = c.c_uint32()
    if ioctl(sock.fileno(), 0x9800000C, c.byref(enabled), c.sizeof(enabled),
             None, 0, c.byref(returned), None, None) != 0:
        raise c.WinError(ws.WSAGetLastError())


def configure_udp(sock):
    if os.name == 'nt':
        _disable_port_unreachable(sock)
    return sock


def safe_error(error):
    code = getattr(error, 'winerror', None)
    label = type(error).__name__
    if isinstance(code, int):
        label += ' (Windows error '+str(code)+')'
    return label+'; inspect the private kit and journal. No automatic retry.'
