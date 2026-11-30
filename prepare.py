#!/usr/bin/env python3
"""Build a private per-device WiOn conversion package. Does not contact the plug."""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from wion_flash import (Rejected, digest, mac, private_json, require,
                        validate_bridge, validate_final)

IMAGE = 'ghcr.io/esphome/esphome@sha256:4a918585150e95e7675be84a347384ff308fde1bd32d0e4472666e1252cc0e8f'
COMMIT = '1c2173927cdf1be61759bcc3b064b9511a18e5d7'

from plug_name import names


def seed_public_cache(source, destination):
    source, destination = Path(source).expanduser().resolve(), Path(destination).resolve()
    require(source != destination and source not in destination.parents, 'Use a separate public dependency cache')
    for name in ('packages', 'platforms'):
        require((source/name).is_dir(), 'Public dependency cache needs packages and platforms')
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ('packages', 'platforms'):
        shutil.copytree(source/name, destination/name)


def main(argv=None, credentials=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--directory', required=True)
    cli.add_argument('--model', required=True, choices=['RC-031W','SP-048W'])
    cli.add_argument('--mac', required=True)
    cli.add_argument('--stock-host', required=True)
    cli.add_argument('--stock-mac', help='Advertised stock interface MAC when different from destination station MAC')
    cli.add_argument('--target-host', required=True, help='Reachable IP/DNS name after joining destination Wi-Fi')
    cli.add_argument('--name', help='Plug friendly name; network hostname is derived with a unique MAC suffix')
    cli.add_argument('--ssid', help='Destination Wi-Fi; prompts if omitted')
    cli.add_argument('--tasmota-cache', help='Trusted prior Tasmota .platformio directory; copies public packages/platforms only')
    cli.add_argument('--cache', help='Existing ESPHome cache directory; defaults to package/cache')
    args = cli.parse_args(argv)
    address = mac(args.mac)
    advertised_mac = mac(args.stock_mac) if args.stock_mac else address
    friendly, hostname = names(args.name, address)
    recovery_ap = 'wion-' + address.replace(':', '')[-6:] + '-recovery'
    for host in [args.stock_host, args.target_host]:
        require(bool(__import__('re').fullmatch('[A-Za-z0-9.-]+', host)), 'Use IP/DNS names, not URLs')
    ssid = credentials[0] if credentials is not None else args.ssid or input('Destination Wi-Fi name: ')
    password = credentials[1] if credentials is not None else getpass.getpass('Destination Wi-Fi password (hidden): ')
    require(1 <= len(ssid.encode()) <= 32, 'Wi-Fi name must be 1..32 UTF-8 bytes')
    require(8 <= len(password.encode()) <= 63, 'WPA2 password must be 8..63 bytes')
    if credentials is None:
        require(getpass.getpass('Repeat Wi-Fi password: ') == password, 'Passwords differ')
    p = Path(args.directory).expanduser().resolve()
    require(not p.exists(), 'Use a new package directory; existing packages are not overwritten')
    repo = next((parent for parent in Path(__file__).resolve().parents
                 if (parent/'.git').exists()), None)
    require(repo is None or (p != repo and repo not in p.parents),
            'Keep private packages outside the Git checkout')
    p.mkdir(mode=0o700, parents=True)
    cache = Path(args.cache).expanduser().resolve() if args.cache else p/'cache'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.umask(0o077)
    key, web, recovery = [secrets.token_urlsafe(24) for _ in range(3)]
    def write(path, text):
        path.write_text(text)
        path.chmod(0o600)
    def run(command, log, cwd=None):
        with (p/log).open('w') as handle:
            result = subprocess.run(command,cwd=cwd,stdout=handle,stderr=subprocess.STDOUT)
        require(result.returncode == 0, 'Build failed; see private '+str(p/log))
    def docker(work, network, tail):
        return ['docker','run','--rm','--platform','linux/amd64','--read-only',
               '--network',network,'--cap-drop','ALL','--security-opt','no-new-privileges',
               '--pids-limit','256','--cpus','2','--memory','2g',
               '--user',f'{os.getuid()}:{os.getgid()}',
               '--tmpfs','/tmp:rw,nosuid,nodev,size=1g',
               '--mount',f'type=bind,src={work},dst=/config',
               '--mount',f'type=bind,src={cache},dst=/cache',
               '-e','HOME=/tmp','-e','ESPHOME_ARDUINO8266_PREFIX=/cache/arduino8266',
               '-e','CCACHE_DISABLE=1','-e','PLATFORMIO_CORE_DIR=/config/.platformio',
               '--workdir','/config','--entrypoint','python',IMAGE,*tail]
    assets = Path(__file__).resolve().parent
    for name in ['bridge.h','link_bridge.py','device_discovery.h']:
        shutil.copyfile(assets/name,p/name)
    private_json(p/'build-meta.json',{'hostname':hostname})
    yaml = f"""esphome:
  name: {hostname}
  libraries:
    - ESP8266WebServer
  includes:
    - wion_mac.h
    - bridge_secrets.h
    - bridge.h
    - device_discovery.h
  on_boot:
    - priority: 1000
      then:
        - lambda: wion_preserve_mac();
    - priority: -100
      then:
        - lambda: wion_bridge::setup();
interval:
  - interval: 10ms
    then:
      - lambda: wion_bridge::loop();
esp8266:
  board: esp01_1m
  board_flash_mode: dout
  early_pin_init: false
  restore_from_flash: false
logger:
  baud_rate: 0
  level: WARN
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  reboot_timeout: 0s
  ap:
    ssid: {recovery_ap}
    password: !secret fallback_password
    ap_timeout: 30s
"""
    write(p/'bridge.yaml',yaml)
    array = ','.join('0x'+v for v in address.split(':'))
    write(p/'wion_mac.h',f"""#pragma once
#include <ESP8266WiFi.h>
extern "C" {{
#include "user_interface.h"
}}
inline void wion_preserve_mac() {{
 WiFi.persistent(false);WiFi.mode(WIFI_STA);
 uint8_t address[6]={{{array}}};
 if(!wifi_set_macaddr(STATION_IF,address)){{WiFi.mode(WIFI_OFF);for(;;)delay(1000);}}
}}
""")
    write(p/'bridge_secrets.h','#pragma once\n#define WION_BRIDGE_KEY "placeholder-key"\n')
    private_json(p/'secrets.yaml',{'wifi_ssid':'placeholder','wifi_password':'placeholder-pass',
                                 'fallback_password':'placeholder-pass'})
    print('Downloading public build dependencies and compiling placeholder loader.',flush=True)
    run(docker(p,'bridge',['-m','esphome','compile','/config/bridge.yaml']), 'bridge-public-build.txt')
    source = p/'Tasmota'
    run(['git','clone','--depth','1','--branch','v16.0.0',
         'https://github.com/arendst/Tasmota.git',str(source)],'source-download.txt')
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip()==COMMIT,
            'Tasmota source revision mismatch')
    if args.tasmota_cache:
        seed_public_cache(args.tasmota_cache, source/'.platformio')
    write(source/'platformio_override.ini',
          '[platformio]\ndefault_envs = tasmota-lite\n[env:tasmota-lite]\nboard_build.flash_mode = dout\n')
    wifi_source=source/'tasmota/tasmota_support/support_wifi.ino'
    text=wifi_source.read_text()
    anchor='  WifiSetMode(WIFI_STA);  // Disable AP mode'
    require(text.count(anchor)==1,'Tasmota MAC-patch location changed')
    patch=f"""\n#ifdef ESP8266
  uint8_t wion_mac[6] = {{{array}}};
  if (!wifi_set_macaddr(STATION_IF, wion_mac)) {{
    digitalWrite(15, LOW); pinMode(15, OUTPUT);
    while (true) {{ delay(1000); }}
  }}
#endif"""
    text=text.replace(anchor,anchor+patch)
    tick='void WifiCheck(uint8_t param)\n{'
    require(text.count(tick)==1,'Tasmota discovery-patch location changed')
    text='#include "include/device_discovery.h"\n'+text.replace(tick,tick+'\n  wion_discovery::poll("tasmota", WION_DISCOVERY_KEY);')
    shutil.copyfile(assets/'device_discovery.h',source/'tasmota/include/device_discovery.h')
    write(wifi_source,text)
    template=json.dumps({'NAME':'WiOn WeMo Plug','GPIO':[0,0,0,0,0,0,0,0,0,32,0,224,0,0],
                         'FLAG':0,'BASE':18},separators=(',',':'))
    def override(ssid_value, pass_value, web_value, discovery_value):
        settings={'MODULE':'USER_MODULE','FALLBACK_MODULE':'255','EMULATION':'EMUL_WEMO',
                  'STA_SSID1':json.dumps(ssid_value),'STA_PASS1':json.dumps(pass_value),
                  'STA_SSID2':'""','STA_PASS2':'""','USER_TEMPLATE':json.dumps(template),
                  'FRIENDLY_NAME':json.dumps(friendly, ensure_ascii=False),
                  'DEVICE_NAME':json.dumps(friendly, ensure_ascii=False),
                  'WIFI_DEFAULT_HOSTNAME':json.dumps(hostname),'APP_POWERON_STATE':'0',
                  'WEB_PASSWORD':json.dumps(web_value),'WION_DISCOVERY_KEY':json.dumps(discovery_value)}
        text='#pragma once\n'
        for k,v in settings.items():text+=f'#undef {k}\n#define {k} {v}\n'
        text+='\n#undef USE_EMULATION_HUE\n#undef USE_TIMERS\n#undef USE_SUNRISE\n#undef USE_RULES\n'
        write(source/'tasmota/user_config_override.h',text)
    override('placeholder','placeholder-pass','placeholder-pass','placeholder-key')
    compile_tasmota=['-m','platformio','run','-e','tasmota-lite','-j','2']
    print('Downloading public Tasmota dependencies and checking small-image build.',flush=True)
    run(docker(source,'bridge',compile_tasmota),'tasmota-public-build.txt')
    # Real credentials are first written after all public dependency downloads.
    private_json(p/'secrets.yaml',{'wifi_ssid':ssid,'wifi_password':password,
                                 'fallback_password':recovery})
    write(p/'bridge_secrets.h','#pragma once\n#define WION_BRIDGE_KEY '+json.dumps(key)+'\n')
    override(ssid,password,web,key)
    print('Compiling destination-network images offline.',flush=True)
    run(docker(p,'none',['-m','esphome','compile','/config/bridge.yaml']),'bridge-private-build.txt')
    run(docker(p,'none',['/config/link_bridge.py']),'bridge-link-private.txt')
    run(docker(source,'none',compile_tasmota),'tasmota-private-build.txt')
    shutil.copyfile(source/'.pio/build/tasmota-lite/firmware.bin',p/'tasmota.bin')
    images={}
    for bank in [1,2]:
        image=(p/f'bridge-user{bank}.bin').read_bytes()
        validate_bridge(image,bank)
        images[f'bridge-user{bank}.bin']={'bytes':len(image),'sha256':digest(image)}
    final=(p/'tasmota.bin').read_bytes()
    validate_final(final)
    images['tasmota.bin']={'bytes':len(final),'sha256':digest(final)}
    profile={'schema':1,'deployment_allowed':True,'model':args.model,'mac':address,'stock_firmware':'1.6.3',
             'stock_identity':'ECO-'+address.replace(':','')[-8:].upper(),
             'stock_host':args.stock_host,'stock_mac':advertised_mac,'target_host':args.target_host,
             'target_ssid':ssid,'plug_name':friendly,'hostname':hostname,'bridge_key':key,'web_password':web,
             'recovery_ap':recovery_ap,'recovery_password':recovery,
             'images':images,'tasmota_commit':COMMIT,'build_container':IMAGE}
    private_json(p/'profile-private.json',profile)
    print('Prepared '+str(p)+'; Tasmota bytes '+str(len(final))+'. No device was contacted.')
    print('Keep this directory private: it contains Wi-Fi credentials, firmware and recovery keys.')


if __name__=='__main__':
    try:
        main()
    except (Rejected,OSError,ValueError,subprocess.SubprocessError) as error:
        print('STOP: '+(str(error) if isinstance(error,Rejected) else type(error).__name__),file=sys.stderr)
        raise SystemExit(1)
