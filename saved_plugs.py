"""Per-plug logins in current-user Windows Credential Manager; no file index."""
import ctypes as c
from ctypes import wintypes as wt
from dataclasses import dataclass
import json
import os
import re
from urllib.parse import urlsplit
from plug_name import names
from saved_wifi import Credential, CredentialError, WindowsStore, GENERIC, LOCAL_MACHINE, NOT_FOUND
from web_access import Access, private_url
import wion_flash as w

PREFIX = 'porcuswine/wion2wemo/plug/'
MAX_BLOB = 2048
MAX_NATIVE_BLOB = 2560


@dataclass(frozen=True)
class Summary:
    name: str
    mac: str
    hostname: str
    url: str
    username: str


def validated(access):
    try:
        address = w.mac(access.mac)
        name, _ = names(access.name, address)
        hostname = access.hostname
        if not isinstance(hostname, str) or (hostname and not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', hostname)):
            raise ValueError()
        url = private_url(urlsplit(access.url).hostname)
        if not url or access.url != url:
            raise ValueError()
        for value, limit in ((access.username,128),(access.password,256)):
            if not isinstance(value,str) or not 1 <= len(value.encode('utf-8')) <= limit or any(ord(x)<32 or ord(x)==127 for x in value):
                raise ValueError()
    except (ValueError,TypeError,AttributeError,w.Rejected):
        raise CredentialError('Enter a plug name, valid station MAC, private IPv4 address, username and password. No saved entry was changed.') from None
    return Access(name,address,hostname,url,access.password,access.username)


def record(access):
    value=validated(access)
    return {'schema':1,'name':value.name,'mac':value.mac,'hostname':value.hostname,
            'url':value.url,'username':value.username,'password':value.password}


def from_record(value):
    if not isinstance(value,dict) or value.get('schema')!=1:
        raise ValueError()
    return validated(Access(value['name'],value['mac'],value['hostname'],value['url'],value['password'],value['username']))


class PlugStore:
    def __init__(self, prefix=PREFIX, api=None, get_error=None):
        if not re.fullmatch(r'porcuswine/wion2wemo/(?:[a-zA-Z0-9_-]+/)*plug/',prefix):
            raise CredentialError('Invalid saved-plug namespace.')
        self.prefix=prefix
        self.skipped=0
        if api is None:
            if os.name!='nt':
                raise CredentialError('Saved plugs is available in the Windows app only.')
            self.api=WindowsStore(prefix).api
            self.get_error=c.get_last_error
            self.api.CredEnumerateW.argtypes=[wt.LPCWSTR,wt.DWORD,c.POINTER(wt.DWORD),c.POINTER(c.POINTER(c.POINTER(Credential)))]
            self.api.CredEnumerateW.restype=wt.BOOL
        else:
            self.api=api
            self.get_error=get_error

    def target(self,address):
        try:
            return self.prefix+w.mac(address).replace(':','')
        except (ValueError,TypeError,AttributeError,w.Rejected):
            raise CredentialError('Select a valid saved plug.') from None

    @staticmethod
    def wipe(entry):
        if entry.CredentialBlob and 0 < entry.CredentialBlobSize <= MAX_NATIVE_BLOB:
            c.memset(entry.CredentialBlob,0,entry.CredentialBlobSize)

    def decode(self,entry):
        target=entry.TargetName or ''
        if entry.Type!=GENERIC or not target.startswith(self.prefix) or not re.fullmatch(r'[0-9a-f]{12}',target[len(self.prefix):]):
            raise ValueError()
        if not entry.CredentialBlob or not 1 <= entry.CredentialBlobSize <= MAX_BLOB:
            raise ValueError()
        data=json.loads(c.string_at(entry.CredentialBlob,entry.CredentialBlobSize).decode('utf-8'))
        access=from_record(data)
        if self.target(access.mac)!=target or entry.UserName!=access.username:
            raise ValueError()
        return access

    def save(self,access):
        value=validated(access)
        data=json.dumps(record(value),ensure_ascii=False,separators=(',',':')).encode('utf-8')
        if len(data)>MAX_BLOB:
            raise CredentialError('Saved plug details are too long. No saved entry was changed.')
        blob=(wt.BYTE*len(data)).from_buffer_copy(data)
        entry=Credential(Type=GENERIC,TargetName=self.target(value.mac),CredentialBlobSize=len(data),
                         CredentialBlob=blob,Persist=LOCAL_MACHINE,UserName=value.username)
        try:
            if not self.api.CredWriteW(c.byref(entry),0):
                raise CredentialError('Windows could not save this plug. The previous entry is unchanged.')
        finally:
            c.memset(blob,0,len(data))
        return Summary(value.name,value.mac,value.hostname,value.url,value.username)

    def load(self,address):
        pointer=c.POINTER(Credential)()
        if not self.api.CredReadW(self.target(address),GENERIC,0,c.byref(pointer)):
            if self.get_error()==NOT_FOUND:
                return None
            raise CredentialError('Windows could not read this saved plug. Try again; recovery kits are unchanged.')
        try:
            return self.decode(pointer.contents)
        except (ValueError,KeyError,TypeError,AttributeError,UnicodeError,CredentialError):
            raise CredentialError('This saved entry could not be read. Import its original private kit again.') from None
        finally:
            self.wipe(pointer.contents)
            self.api.CredFree(pointer)

    def list(self):
        count=wt.DWORD()
        entries=c.POINTER(c.POINTER(Credential))()
        self.skipped=0
        if not self.api.CredEnumerateW(self.prefix+'*',0,c.byref(count),c.byref(entries)):
            if self.get_error()==NOT_FOUND:
                return []
            raise CredentialError('Windows could not list saved plugs. No entries were changed.')
        result=[]
        try:
            for index in range(count.value):
                entry=entries[index].contents
                try:
                    access=self.decode(entry)
                    result.append(Summary(access.name,access.mac,access.hostname,access.url,access.username))
                except (ValueError,KeyError,TypeError,AttributeError,UnicodeError,CredentialError):
                    self.skipped+=1
                finally:
                    self.wipe(entry)
        finally:
            self.api.CredFree(entries)
        return sorted(result,key=lambda x:(x.name.casefold(),x.mac))

    def forget(self,address):
        if not self.api.CredDeleteW(self.target(address),GENERIC,0) and self.get_error()!=NOT_FOUND:
            raise CredentialError('Windows could not forget this plug. Recovery kits are unchanged.')
