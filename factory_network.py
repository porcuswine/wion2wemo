"""Exact-target WiOn stock discovery and Wi-Fi provisioning; no relay/firmware commands."""
import datetime
import ipaddress
import secrets
import socket
import struct
import time
import wion_flash as w
from udp_transport import configure_udp


def udp_socket(local_ip,index,port=8900):
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    try:
        configure_udp(sock)
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
        if hasattr(socket,'IP_UNICAST_IF'):sock.setsockopt(socket.IPPROTO_IP,socket.IP_UNICAST_IF,struct.pack('!I',index))
        elif __import__('os').name=='nt':sock.setsockopt(socket.IPPROTO_IP,31,struct.pack('!I',index))
        sock.bind((local_ip,port));sock.settimeout(.4)
        return sock
    except Exception:sock.close();raise


def discover(local_ip,index,identity,destination,timeout=12):
    packet=bytearray(128);now=datetime.datetime.now()
    struct.pack_into('<HBBL',packet,24,now.year,now.month,now.day,now.hour*3600+now.minute*60+now.second)
    with udp_socket(local_ip,index) as sock:
        deadline=time.monotonic()+timeout;next_send=0
        while time.monotonic()<deadline:
            if time.monotonic()>=next_send:
                for port in (25,5888):sock.sendto(packet,(destination,port))
                next_send=time.monotonic()+2
            try:data,peer=sock.recvfrom(4096)
            except socket.timeout:continue
            if len(data)!=struct.calcsize(w.DISCOVERY):continue
            try:info=w.parse_discovery(data)
            except (ValueError,w.Rejected):continue
            if info['identity']!=identity:continue
            w.require(info['firmware']=='1.6.3','Unsupported stock firmware')
            w.require(ipaddress.ip_address(peer[0]).is_private,'Unexpected stock network address')
            return peer[0],data,info
    raise w.Rejected('The selected stock plug did not answer. Target Wi-Fi must allow local device communication.')


def discover_all(local_ip,index,destination,timeout=8):
    """List stock plugs on one selected LAN; discovery only, no settings writes."""
    packet=bytearray(128);now=datetime.datetime.now()
    struct.pack_into('<HBBL',packet,24,now.year,now.month,now.day,now.hour*3600+now.minute*60+now.second)
    found={}
    with udp_socket(local_ip,index) as sock:
        deadline=time.monotonic()+timeout;next_send=0
        while time.monotonic()<deadline:
            if time.monotonic()>=next_send:
                for port in (25,5888):sock.sendto(packet,(destination,port))
                next_send=time.monotonic()+2
            try:data,peer=sock.recvfrom(4096)
            except socket.timeout:continue
            if len(data)!=struct.calcsize(w.DISCOVERY):continue
            try:
                info=w.parse_discovery(data);address=w.mac(info['mac'])
                if info['firmware']!='1.6.3' or not address.startswith('38:2b:78:'):continue
                if info['identity']!='ECO-'+address.replace(':','')[-8:].upper():continue
                if not ipaddress.ip_address(peer[0]).is_private:continue
            except (ValueError,w.Rejected,KeyError):continue
            found[info['identity']]={'host':peer[0],'info':info}
    return list(found.values())


def control_packet(body,command,sequence,client,size):
    packet=bytearray(128);struct.pack_into('<IHHH',packet,0,command,0,sequence,size)
    for dest,src,length in ((10,0,6),(16,6,32),(48,38,32),(80,70,32)):packet[dest:dest+length]=body[src:src+length]
    struct.pack_into('<II',packet,112,0,int(time.time()*1000)&0xffffffff)
    struct.pack_into('<I',packet,124,client)
    return bytes(packet)


def field(data,start,size):
    return data[start:start+size].split(b'\0',1)[0].rstrip(b' ')


def correlation_failures(reply,request):
    if len(reply)<128:return ['short_header']
    checks={'command':reply[0:4]==request[0:4], 'sequence':reply[6:8]==request[6:8],
            'time':reply[116:120]==request[116:120], 'client':reply[124:128]==request[124:128],
            'identity':field(reply,16,32)==field(request,16,32) and field(reply,80,32)==field(request,80,32)}
    return [name for name,valid in checks.items() if not valid]


def correlated(reply,request):
    return not correlation_failures(reply,request)


def read_settings(sock,host,initial):
    from collections import Counter
    rejected=Counter();packets=0
    # Only read requests are retried. The subsequent settings write remains exactly once.
    for attempt in range(3):
        sequence=secrets.randbelow(30000)+1;client=secrets.randbelow(0x7ffffffe)+1
        request=control_packet(initial,327685,sequence,client,0)
        sock.sendto(request,(host,80));deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            try:packet,peer=sock.recvfrom(4096)
            except socket.timeout:continue
            packets+=1
            if peer!=(host,80):rejected['peer']+=1;continue
            failures=correlation_failures(packet,request)
            if failures:
                rejected.update(failures);continue
            if len(packet)!=492 or struct.unpack_from('<H',packet,8)[0]!=364:
                rejected['extent']+=1;continue
            if struct.unpack_from('<H',packet,4)[0]!=0:
                rejected['status']+=1;continue
            body=packet[128:]
            if any(field(body,start,size)!=field(initial,start,size) for start,size in ((0,6),(6,32),(70,32))):
                rejected['body_identity']+=1;continue
            return request,body
    detail=', '.join(name+'='+str(count) for name,count in sorted(rejected.items())) or 'none'
    raise w.Rejected('Stock settings read failed after 3 read-only requests; packets='+str(packets)+
                     '; rejected: '+detail+'. No Wi-Fi settings or firmware written. Keep this message for diagnosis.')


def wifi_body(original,ssid,password):
    w.require(len(original)==364,'Invalid stock settings extent')
    ssid_bytes=ssid.encode('utf-8');password_bytes=password.encode('utf-8')
    w.require(1<=len(ssid_bytes)<=32 and 8<=len(password_bytes)<=63,'Invalid target Wi-Fi settings')
    w.require(b'\0' not in ssid_bytes+password_bytes,'Wi-Fi settings contain NUL')
    output=bytearray(original)
    output[116:180]=ssid_bytes.ljust(64,b'\0');output[180:244]=password_bytes.ljust(64,b'\0')
    w.require(output[:116]==original[:116] and output[244:]==original[244:],'Non-Wi-Fi stock settings changed')
    return bytes(output)


def provision(local_ip,index,identity,ssid,password):
    host,description,info=discover(local_ip,index,identity,'192.168.4.1')
    w.require(host=='192.168.4.1','Not connected to the selected factory hotspot')
    initial=bytearray(364)
    for dest,src,length in ((0,4,6),(6,10,32),(38,42,32),(70,74,32)):initial[dest:dest+length]=description[src:src+length]
    with udp_socket(local_ip,index) as sock:
        request,body=read_settings(sock,host,initial)
        prepared=wifi_body(body,ssid,password)
        sequence=struct.unpack_from('<H',request,6)[0]
        client=struct.unpack_from('<I',request,124)[0]
        # Exactly one settings write, with all non-Wi-Fi bytes preserved.
        frame=control_packet(prepared,327684,sequence+1,client,364)+prepared
        sock.sendto(frame,(host,80))
    return {'identity':identity,'settings_write_count':1,'only_wifi_slots_changed':True,
            'firmware_commands_sent':False,'relay_commands_sent':False}
