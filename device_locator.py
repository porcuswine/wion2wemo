"""Authenticated LAN discovery; never spray HTTP credentials across addresses."""
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
from factory_network import udp_socket
import wion_flash as w


def verified_reply(data,peer,nonce,role,profile):
    try:
        reply=json.loads(data)
        if reply.get('kind')!='wion-discovery-v1' or reply.get('role')!=role or reply.get('nonce')!=nonce:return None
        if w.mac(reply['station_mac'])!=profile['mac'] or reply['ip']!=peer:return None
        if not ipaddress.ip_address(peer).is_private:return None
        message='|'.join((nonce,role,reply['station_mac'],reply['ip'])).encode()
        expected=hmac.new(profile['bridge_key'].encode(),message,hashlib.sha256).hexdigest()
        return peer if hmac.compare_digest(expected,reply.get('signature','')) else None
    except (KeyError,ValueError,w.Rejected,TypeError):return None


def locate(local_ip,mask,index,role,profile,timeout=90):
    destination=str(ipaddress.ip_interface(local_ip+'/'+mask).network.broadcast_address)
    nonce=secrets.token_hex(16);packet=('WION_DISCOVER '+nonce).encode()
    with udp_socket(local_ip,index,port=49194) as sock:
        deadline=time.monotonic()+timeout;next_send=0
        while time.monotonic()<deadline:
            if time.monotonic()>=next_send:
                sock.sendto(packet,(destination,49193));next_send=time.monotonic()+1
            try:data,peer=sock.recvfrom(2048)
            except socket.timeout:continue
            result=verified_reply(data,peer[0],nonce,role,profile)
            if result:return result
    raise w.Rejected('Could not find the authenticated '+role+' on target Wi-Fi. Check local peer communication; no write retry was sent.')
