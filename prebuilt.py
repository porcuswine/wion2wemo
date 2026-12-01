"""Personalize bundled release firmware locally; no compiler, Docker or internet."""
import binascii
import json
import os
import re
from pathlib import Path
import secrets
import struct
import sys
import time
import wion_flash as w
from private_files import private_directory
from plug_name import names

MAGIC=b'WIONCFGv1_SLOT!!'
SIZE=332
FIELDS=[('hostname',32),('ssid',33),('password',64),('friendly',32),('key',33),('web',33),('recovery_ap',33),('recovery_password',33)]
FILES=('bridge-user1.bin','bridge-user2.bin','tasmota.bin')


def assets():return Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))/'firmware'


def configuration(request, key, web, recovery):
    friendly,hostname=names(request.get('plug_name'),request['mac'])
    ssid,password=request['ssid'],request['password']
    w.require(1<=len(ssid.encode())<=32 and 8<=len(password.encode())<=63,'Enter a valid Wi-Fi name and WPA2 password')
    w.require('\0' not in ssid+password,'Wi-Fi settings cannot contain NUL')
    model={'RC-031W':1,'SP-048W':2}.get(request['model']);w.require(bool(model),'Unsupported model')
    data=bytearray(SIZE);data[:16]=MAGIC;struct.pack_into('<III',data,16,1,SIZE,0)
    data[28:34]=bytes.fromhex(w.mac(request['mac']).replace(':',''));data[34]=model
    values={'hostname':hostname,'ssid':ssid,'password':password,'friendly':friendly,'key':key,'web':web,
            'recovery_ap':'wion-'+request['mac'].replace(':','')[-6:]+'-recovery','recovery_password':recovery}
    offset=36
    for name,size in FIELDS:
        value=values[name].encode('utf-8');w.require(len(value)<size and b'\0' not in value,'Configuration field exceeds reserved space')
        data[offset:offset+len(value)]=value;offset+=size
    struct.pack_into('<I',data,24,binascii.crc32(data)&0xffffffff)
    return bytes(data),values


def validate_configuration(data):
    w.require(len(data)==SIZE and data[:16]==MAGIC,'Configuration format rejected')
    version,size,crc=struct.unpack_from('<III',data,16)
    check=bytearray(data);check[24:28]=bytes(4)
    w.require(version==1 and size==SIZE and crc==(binascii.crc32(check)&0xffffffff),'Configuration checksum/ABI rejected')
    w.require(data[34] in (1,2) and not data[28]&1 and data[35]==0 and data[-3:]==bytes(3),'Configuration model/MAC/padding rejected')
    offset=36;values={}
    for name,size in FIELDS:
        field=data[offset:offset+size];w.require(b'\0' in field,'Configuration string is not terminated')
        text,tail=field.split(b'\0',1);w.require(not any(tail),'Configuration string padding rejected')
        values[name]=text.decode('utf-8');w.require(bool(values[name]),'Empty configuration field');offset+=size
    w.require(bool(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',values['hostname'])),'Invalid configuration hostname')
    w.require(all(re.fullmatch(r'[A-Za-z0-9_-]{32}',values[k]) for k in ('key','web','recovery_password')),'Invalid per-device key')
    return values


def config_in_ram_image(data,kind,offset):
    pos=0x1000 if kind=='tasmota.bin' else 16+struct.unpack_from('<I',data,12)[0]
    cur=pos+8
    for _ in range(data[pos+1]):
        address,size=struct.unpack_from('<II',data,cur);cur+=8
        if cur<=offset and offset+SIZE<=cur+size:
            return 0x3ffe0000<=address and address+size<=0x40000000
        cur+=size
    return False


def checksum_v1(data,pos):
    w.require(data[pos]==0xe9 and 1<=data[pos+1]<=16,'Image layout rejected')
    cur=pos+8;checksum=0xef
    for _ in range(data[pos+1]):
        _,size=struct.unpack_from('<II',data,cur);cur+=8
        w.require(cur+size<=len(data),'Image extent rejected')
        for byte in data[cur:cur+size]:checksum^=byte
        cur+=size
    end=(cur//16)*16+15;w.require(end<len(data),'Image checksum extent rejected');data[end]=checksum


def personalize(template,config,kind):
    validate_configuration(config)
    w.require(template.count(MAGIC)==1,'Expected exactly one configuration slot')
    data=bytearray(template);offset=data.index(MAGIC)
    w.require(offset+SIZE<=len(data) and config_in_ram_image(data,kind,offset),'Configuration slot is not a loaded RAM initializer')
    w.require(data[offset+16:offset+24]==struct.pack('<II',1,SIZE),'Configuration ABI mismatch')
    w.require(data[offset+24:offset+SIZE]==bytes(SIZE-24),'Release template already personalized')
    data[offset:offset+SIZE]=config
    if kind.startswith('bridge-user'):
        bank=int(kind[11]);w.validate_bridge(template,bank)
        size=struct.unpack_from('<I',data,12)[0];checksum_v1(data,16+size)
        crc=binascii.crc32(data[:-4])&0xffffffff;crc=crc^0xffffffff if crc&0x80000000 else crc+1
        struct.pack_into('<I',data,len(data)-4,crc);w.validate_bridge(data,bank)
    else:
        w.require(kind=='tasmota.bin','Unknown image');w.validate_final(template)
        candidates=[p for p in (0xff8,0x1010) if struct.unpack_from('<I',data,p)[0]==len(data)]
        w.require(len(candidates)==1,'Arduino image metadata rejected');meta=candidates[0]
        data[meta:meta+8]=bytes(8);checksum_v1(data,0);checksum_v1(data,0x1000)
        crc=w.crc8266(data);struct.pack_into('<II',data,meta,len(data),crc);w.validate_final(data)
    return bytes(data)


def check_templates(folder=None):
    folder=Path(folder) if folder else assets()
    w.require((folder/'manifest.json').is_file(),'Bundled firmware is missing. Download the current complete Windows executable.')
    manifest=json.loads((folder/'manifest.json').read_text());w.require(manifest['format']==1,'Unsupported firmware release')
    data={}
    for name in FILES:
        content=(folder/name).read_bytes();expected=manifest['images'][name]
        w.require(len(content)==expected['bytes'] and w.digest(content)==expected['sha256'],'Bundled firmware failed integrity verification')
        w.require(content.count(MAGIC)==1,'Bundled configuration slot missing or ambiguous')
        if name=='tasmota.bin':w.validate_final(content)
        else:w.validate_bridge(content,int(name[11]))
        data[name]=content
    return manifest,data


def create_kit(request,kit,progress=print,folder=None):
    start=time.monotonic();manifest,templates=check_templates(folder)
    kit=Path(kit).expanduser().resolve();w.require(not kit.exists(),'Choose a new private kit directory')
    w.require(not any((p/'.git').exists() for p in (kit,*kit.parents)),'Keep private kits outside Git')
    address=w.mac(request['mac']);stock_mac=w.mac(request['stock_mac'])
    w.require(request['stock_identity']=='ECO-'+address.replace(':','')[-8:].upper(),'Factory identity differs from the destination MAC')
    key,web,recovery=[secrets.token_urlsafe(24) for _ in range(3)]
    config,values=configuration(request,key,web,recovery)
    private_directory(kit);images={}
    for name,template in templates.items():
        content=personalize(template,config,name)
        with os.fdopen(os.open(kit/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as out:out.write(content)
        images[name]={'bytes':len(content),'sha256':w.digest(content)}
    profile={'schema':1,'deployment_allowed':True,'model':request['model'],'mac':address,'stock_mac':stock_mac,
             'stock_firmware':'1.6.3','stock_identity':request['stock_identity'],'stock_host':request['stock_host'],
             'target_host':'pending.invalid','target_ssid':request['ssid'],'plug_name':values['friendly'],'hostname':values['hostname'],
             'bridge_key':key,'web_password':web,'recovery_ap':values['recovery_ap'],'recovery_password':recovery,
             'images':images,'firmware_release':manifest['release'],'prebuilt':True}
    w.private_json(kit/'profile-private.json',profile);w.load_package(kit)
    progress('Plug settings and recovery files prepared locally; no image download or compilation required.')
    return {'kit':str(kit),'seconds':round(time.monotonic()-start,3)}
