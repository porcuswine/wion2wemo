"""Opt-in, current-user Windows Credential Manager storage; no plaintext fallback."""
import ctypes
from ctypes import wintypes as wt
import json
import os

TARGET = 'porcuswine/wion2wemo/target-wifi'
GENERIC = 1
LOCAL_MACHINE = 2
NOT_FOUND = 1168


class CredentialError(Exception):
    pass


def validate(ssid, password, repeat):
    if not 1 <= len(ssid.encode('utf-8')) <= 32 or any(c in ssid for c in '\x00\r\n'):
        raise CredentialError('Enter a Wi-Fi name of 1–32 bytes without control characters.')
    if not 8 <= len(password.encode('utf-8')) <= 63 or any(c in password for c in '\x00\r\n'):
        raise CredentialError('Enter a WPA2 password of 8–63 bytes without control characters.')
    if password != repeat:
        raise CredentialError('Wi-Fi passwords differ.')


class Credential(ctypes.Structure):
    _fields_ = [('Flags', wt.DWORD), ('Type', wt.DWORD), ('TargetName', wt.LPWSTR),
                ('Comment', wt.LPWSTR), ('LastWritten', wt.FILETIME),
                ('CredentialBlobSize', wt.DWORD), ('CredentialBlob', ctypes.POINTER(wt.BYTE)),
                ('Persist', wt.DWORD), ('AttributeCount', wt.DWORD),
                ('Attributes', ctypes.c_void_p), ('TargetAlias', wt.LPWSTR), ('UserName', wt.LPWSTR)]


class WindowsStore:
    def __init__(self, target=TARGET):
        if os.name != 'nt':
            raise CredentialError('Saving Wi-Fi is available in the Windows app only.')
        self.target = target
        self.api = ctypes.WinDLL('Advapi32.dll', use_last_error=True)
        self.api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wt.DWORD]
        self.api.CredWriteW.restype = wt.BOOL
        self.api.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.POINTER(Credential))]
        self.api.CredReadW.restype = wt.BOOL
        self.api.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
        self.api.CredDeleteW.restype = wt.BOOL
        self.api.CredFree.argtypes = [ctypes.c_void_p]
        self.api.CredFree.restype = None

    def save(self, ssid, password, repeat):
        validate(ssid, password, repeat)
        data = json.dumps({'ssid': ssid, 'password': password}, ensure_ascii=False).encode('utf-8')
        blob = (wt.BYTE * len(data)).from_buffer_copy(data)
        entry = Credential(Type=GENERIC, TargetName=self.target, CredentialBlobSize=len(data),
                           CredentialBlob=blob, Persist=LOCAL_MACHINE, UserName='WiOn2WeMo')
        try:
            if not self.api.CredWriteW(ctypes.byref(entry), 0):
                raise CredentialError('Windows could not save Wi-Fi. Your previous saved network is unchanged.')
        finally:
            ctypes.memset(blob, 0, len(data))

    def load(self):
        pointer = ctypes.POINTER(Credential)()
        if not self.api.CredReadW(self.target, GENERIC, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == NOT_FOUND:
                return None
            raise CredentialError('Windows could not read saved Wi-Fi. Enter it manually or try again later.')
        try:
            entry = pointer.contents
            if not 1 <= entry.CredentialBlobSize <= 2048:
                raise ValueError('Invalid size')
            data = json.loads(ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize).decode('utf-8'))
            ssid, password = data['ssid'], data['password']
            validate(ssid, password, password)
            return ssid, password
        except (ValueError, KeyError, TypeError, AttributeError, CredentialError):
            raise CredentialError('Saved Wi-Fi could not be read. Forget it and save the network again.') from None
        finally:
            if pointer.contents.CredentialBlob and pointer.contents.CredentialBlobSize <= 2048:
                ctypes.memset(pointer.contents.CredentialBlob, 0, pointer.contents.CredentialBlobSize)
            self.api.CredFree(pointer)

    def forget(self):
        if not self.api.CredDeleteW(self.target, GENERIC, 0) and ctypes.get_last_error() != NOT_FOUND:
            raise CredentialError('Windows could not forget saved Wi-Fi. Try again later.')
