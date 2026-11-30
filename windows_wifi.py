"""Scoped Windows Native Wi-Fi/IP Helper operations; no netsh parsing or password files."""
import ctypes as c
import ipaddress
import os
import socket
import time
import uuid
from xml.sax.saxutils import escape
import wion_flash as w
from windows_firewall import SetupFirewall

D=c.c_uint32;B=c.c_int32;P=c.c_void_p;W=c.c_wchar_p

class GUID(c.Structure):
    _fields_=[('a',D),('b',c.c_uint16),('c',c.c_uint16),('d',c.c_ubyte*8)]
class SSID(c.Structure):
    _fields_=[('length',D),('data',c.c_ubyte*32)]
class Interface(c.Structure):
    _fields_=[('guid',GUID),('description',c.c_wchar*256),('state',D)]
class Available(c.Structure):
    _fields_=[('profile',c.c_wchar*256),('ssid',SSID),('bss',D),('count',D),('connectable',B),
             ('reason',D),('phy_count',D),('phy',D*8),('more',B),('signal',D),('security',B),
             ('auth',D),('cipher',D),('flags',D),('reserved',D)]
class Association(c.Structure):
    _fields_=[('ssid',SSID),('bss',D),('mac',c.c_ubyte*6),('phy',D),('index',D),('signal',D),('rx',D),('tx',D)]
class Security(c.Structure):
    _fields_=[('enabled',B),('onex',B),('auth',D),('cipher',D)]
class Connection(c.Structure):
    _fields_=[('state',D),('mode',D),('profile',c.c_wchar*256),('association',Association),('security',Security)]
class Parameters(c.Structure):
    _fields_=[('mode',D),('profile',W),('ssid',P),('bssid_list',P),('bss',D),('flags',D)]
class IPString(c.Structure):pass
IPString._fields_=[('next',c.POINTER(IPString)),('ip',c.c_char*16),('mask',c.c_char*16),('context',D)]
class Adapter(c.Structure):pass
Adapter._fields_=[('next',c.POINTER(Adapter)),('combo',D),('name',c.c_char*260),('description',c.c_char*132),
                 ('mac_length',D),('mac',c.c_ubyte*8),('index',D),('type',D),('dhcp',D),('current',c.POINTER(IPString)),
                 ('addresses',IPString),('gateways',IPString),('dhcp_server',IPString),('wins',B),
                 ('primary_wins',IPString),('secondary_wins',IPString),('lease_start',c.c_int64),('lease_end',c.c_int64)]


def ssid_text(value):
    w.require(value.length<=32,'Invalid Windows SSID length')
    return bytes(value.data[:value.length]).decode('utf-8',errors='strict')


def profile_xml(name,ssid,password=None):
    w.require(1<=len(ssid.encode())<=32,'Wi-Fi name must be 1..32 bytes')
    if password is not None:w.require(8<=len(password.encode())<=63,'WPA2 password must be 8..63 bytes')
    auth='open' if password is None else 'WPA2PSK';cipher='none' if password is None else 'AES'
    key='' if password is None else '<sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>'+escape(password)+'</keyMaterial></sharedKey>'
    return ('<?xml version="1.0"?><WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1"><name>'+escape(name)+
            '</name><SSIDConfig><SSID><hex>'+ssid.encode().hex()+'</hex><name>'+escape(ssid)+
            '</name></SSID></SSIDConfig><connectionType>ESS</connectionType><connectionMode>manual</connectionMode><MSM><security><authEncryption><authentication>'+auth+
            '</authentication><encryption>'+cipher+'</encryption><useOneX>false</useOneX></authEncryption>'+key+'</security></MSM></WLANProfile>')


class NativeWifi:
    def __init__(self,guid=None):
        w.require(os.name=='nt','Automatic Wi-Fi setup requires Windows with a Wi-Fi adapter')
        self.api=c.WinDLL('wlanapi.dll');self.ip=c.WinDLL('iphlpapi.dll');self.handle=P();self.created=[];self.address_context=None
        signatures={
            'WlanOpenHandle':[D,P,c.POINTER(D),c.POINTER(P)],'WlanCloseHandle':[P,P],
            'WlanEnumInterfaces':[P,P,c.POINTER(P)],'WlanGetAvailableNetworkList':[P,c.POINTER(GUID),D,P,c.POINTER(P)],
            'WlanQueryInterface':[P,c.POINTER(GUID),D,P,c.POINTER(D),c.POINTER(P),c.POINTER(D)],
            'WlanSetProfile':[P,c.POINTER(GUID),D,W,W,B,P,c.POINTER(D)],
            'WlanConnect':[P,c.POINTER(GUID),c.POINTER(Parameters),P],
            'WlanDisconnect':[P,c.POINTER(GUID),P],'WlanDeleteProfile':[P,c.POINTER(GUID),W,P],
            'WlanScan':[P,c.POINTER(GUID),P,P,P]}
        for name,args in signatures.items():getattr(self.api,name).argtypes=args;getattr(self.api,name).restype=D
        self.api.WlanFreeMemory.argtypes=[P];self.api.WlanFreeMemory.restype=None
        self.ip.GetAdaptersInfo.argtypes=[c.POINTER(Adapter),c.POINTER(D)];self.ip.GetAdaptersInfo.restype=D
        self.ip.AddIPAddress.argtypes=[D,D,D,c.POINTER(D),c.POINTER(D)];self.ip.AddIPAddress.restype=D
        self.ip.DeleteIPAddress.argtypes=[D];self.ip.DeleteIPAddress.restype=D
        version=D();self.check(self.api.WlanOpenHandle(2,None,c.byref(version),c.byref(self.handle)),'Open Wi-Fi service')
        pointer=P()
        try:
            self.check(self.api.WlanEnumInterfaces(self.handle,None,c.byref(pointer)),'List Wi-Fi adapters')
            items=self.items(pointer,Interface)
            if guid:items=[x for x in items if bytes(x.guid)==guid]
            w.require(bool(items),'Enable a Wi-Fi adapter before starting')
            chosen=sorted(items,key=lambda x:x.state!=1)[0]
            self.guid=GUID.from_buffer_copy(bytes(chosen.guid));self.description=chosen.description
        except Exception:
            self.api.WlanCloseHandle(self.handle,None);raise
        finally:
            if pointer:self.api.WlanFreeMemory(pointer)
        self.firewall=SetupFirewall()
        try:self.firewall.open()
        except Exception:
            self.api.WlanCloseHandle(self.handle,None);raise

    @staticmethod
    def check(code,action):
        if code==5:raise w.Rejected(action+': Windows denied access. Allow desktop Wi-Fi/location access and run the app with its administrator prompt.')
        w.require(code==0,action+' failed (Windows code '+str(code)+')')

    @staticmethod
    def items(pointer,kind):
        w.require(bool(pointer),'Windows returned no network data')
        count=D.from_address(pointer.value).value;w.require(count<=1024,'Invalid Windows network list')
        return [kind.from_buffer_copy(bytes(x)) for x in (kind*count).from_address(pointer.value+8)]

    def snapshot(self):
        size=D();pointer=P();opcode=D()
        code=self.api.WlanQueryInterface(self.handle,c.byref(self.guid),7,None,c.byref(size),c.byref(pointer),c.byref(opcode))
        if code==5023:return None
        self.check(code,'Read current Wi-Fi')
        try:
            w.require(size.value>=c.sizeof(Connection),'Invalid Windows connection data')
            data=Connection.from_buffer_copy(c.string_at(pointer,c.sizeof(Connection)))
            return {'profile':data.profile,'ssid':ssid_text(data.association.ssid)} if data.state==1 else None
        finally:self.api.WlanFreeMemory(pointer)

    def scan(self):
        self.check(self.api.WlanScan(self.handle,c.byref(self.guid),None,None,None),'Scan Wi-Fi')
        time.sleep(3)
        pointer=P()
        self.check(self.api.WlanGetAvailableNetworkList(self.handle,c.byref(self.guid),0,None,c.byref(pointer)),'List nearby Wi-Fi')
        try:
            networks=[]
            for x in self.items(pointer,Available):
                try:name=ssid_text(x.ssid)
                except UnicodeDecodeError:continue
                if w.re.fullmatch(r'ECO-[0-9A-Fa-f]{8}',name):networks.append({'ssid':name,'signal':int(x.signal)})
            return sorted({n['ssid']:n for n in networks}.values(),key=lambda x:-x['signal'])
        finally:self.api.WlanFreeMemory(pointer)

    def connect_profile(self,name,ssid,timeout=40):
        self.remove_factory_address()
        parameters=Parameters(0,name,None,None,1,0)
        self.check(self.api.WlanConnect(self.handle,c.byref(self.guid),c.byref(parameters),None),'Connect Wi-Fi')
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            current=self.snapshot()
            if current and current['profile']==name and current['ssid']==ssid:return
            time.sleep(1)
        raise w.Rejected('Windows could not join '+ssid+'. Check the Wi-Fi password and signal; no automatic firmware retry.')

    def connect(self,ssid,password=None):
        name='wion2wemo-'+uuid.uuid4().hex
        reason=D();xml=profile_xml(name,ssid,password)
        self.check(self.api.WlanSetProfile(self.handle,c.byref(self.guid),2,xml,None,False,None,c.byref(reason)),'Create temporary Wi-Fi profile')
        self.created.append(name);self.connect_profile(name,ssid)

    def adapter(self):
        length=D();code=self.ip.GetAdaptersInfo(None,c.byref(length));w.require(code in (0,111),'Cannot inspect adapter IPv4 configuration')
        buffer=c.create_string_buffer(length.value);pointer=c.cast(buffer,c.POINTER(Adapter))
        self.check(self.ip.GetAdaptersInfo(pointer,c.byref(length)),'Read adapter IPv4 configuration')
        wanted=str(uuid.UUID(bytes_le=bytes(self.guid))).lower();seen=0
        while pointer and seen<128:
            data=pointer.contents;name=data.name.decode(errors='replace').strip('{}').lower()
            if name==wanted:
                addresses=[];node=c.pointer(data.addresses);count=0
                while node and count<32:
                    item=node.contents;ip=item.ip.decode();mask=item.mask.decode()
                    if ip and ip!='0.0.0.0':addresses.append((ip,mask))
                    node=item.next;count+=1
                return int(data.index),addresses
            pointer=data.next;seen+=1
        raise w.Rejected('The selected Wi-Fi adapter has no IPv4 configuration')

    def factory_link(self):
        end=time.monotonic()+10
        while time.monotonic()<end:
            index,addresses=self.adapter()
            for ip,mask in addresses:
                if ipaddress.ip_address(ip) in ipaddress.ip_network('192.168.4.0/24'):return ip,index
            time.sleep(1)
        context=D();instance=D()
        address=int.from_bytes(socket.inet_aton('192.168.4.20'),'little');mask=int.from_bytes(socket.inet_aton('255.255.255.0'),'little')
        self.check(self.ip.AddIPAddress(address,mask,index,c.byref(context),c.byref(instance)),'Temporarily address factory Wi-Fi')
        self.address_context=context.value;time.sleep(2)
        return '192.168.4.20',index

    def lan_link(self,timeout=35):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            index,addresses=self.adapter()
            for ip,mask in addresses:
                address=ipaddress.ip_address(ip)
                if address.is_private and not address.is_link_local and not address.is_loopback:return ip,mask,index
            time.sleep(1)
        raise w.Rejected('Target Wi-Fi joined but no local IPv4 address was assigned')

    def remove_factory_address(self):
        if self.address_context is not None:
            self.check(self.ip.DeleteIPAddress(self.address_context),'Remove temporary factory address')
            self.address_context=None

    def restore(self,snapshot):
        self.remove_factory_address()
        if snapshot:self.connect_profile(snapshot['profile'],snapshot['ssid'])
        else:self.check(self.api.WlanDisconnect(self.handle,c.byref(self.guid),None),'Restore disconnected Wi-Fi state')

    def close(self):
        try:
            self.remove_factory_address()
            try:current=self.snapshot()
            except Exception:return
            active=current['profile'] if current else None
            for name in self.created:
                if name!=active:self.api.WlanDeleteProfile(self.handle,c.byref(self.guid),name,None)
        finally:
            try:self.firewall.close()
            finally:self.api.WlanCloseHandle(self.handle,None)
