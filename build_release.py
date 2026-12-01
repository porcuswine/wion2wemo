"""Maintainer-only reproducible generic firmware build. No device connection or private inputs."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import hashlib
import prepare
from wion_flash import require,validate_bridge,validate_final
from prebuilt import MAGIC,SIZE,FILES


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--directory',required=True);cli.add_argument('--cache',required=True);cli.add_argument('--tasmota-cache')
    args=cli.parse_args();p=Path(args.directory).resolve();require(not p.exists(),'New build directory required');p.mkdir(mode=0o700)
    cache=Path(args.cache).resolve();assets=Path(__file__).resolve().parent
    def write(name,text):q=p/name;q.parent.mkdir(parents=True,exist_ok=True);q.write_text(text)
    def run(command,log,cwd=None):
        with (p/log).open('w') as out:r=subprocess.run(command,cwd=cwd,stdout=out,stderr=subprocess.STDOUT)
        require(r.returncode==0,'Release build failed: '+str(p/log))
    def docker(work,tail):return ['docker','run','--rm','--platform','linux/amd64','--cpus','2','--memory','2g','-e','CCACHE_DISABLE=1','--user',f'{os.getuid()}:{os.getgid()}',
        '-e','HOME=/tmp','-e','ESPHOME_ARDUINO8266_PREFIX=/cache/arduino8266','-e','PLATFORMIO_CORE_DIR=/config/.platformio',
        '--mount',f'type=bind,src={work},dst=/config','--mount',f'type=bind,src={cache},dst=/cache','--workdir','/config',
        '--entrypoint','python',prepare.IMAGE,*tail]
    for name in ('firmware_config.h','bridge.h','device_discovery.h','link_bridge.py'):shutil.copyfile(assets/name,p/name)
    write('bridge_secrets.h','#pragma once\n#include "firmware_config.h"\n#define WION_BRIDGE_KEY wion_config::text(wion_config::value.key)\n')
    write('loader_bootstrap.h',r"""#pragma once
#include "firmware_config.h"
namespace wion_bootstrap {
uint32_t started=0;bool recovery=false;
void setup(){
 digitalWrite(15,LOW);pinMode(15,OUTPUT);wion_config::require_valid();
 WiFi.persistent(false);WiFi.mode(WIFI_STA);wion_config::preserve_mac();
 WiFi.hostname(wion_config::text(wion_config::value.hostname));
 WiFi.begin(wion_config::text(wion_config::value.ssid),wion_config::text(wion_config::value.password));started=millis();
}
void poll(){
 if(!recovery&&WiFi.status()!=WL_CONNECTED&&millis()-started>30000){
  WiFi.mode(WIFI_AP_STA);WiFi.softAP(wion_config::text(wion_config::value.recovery_ap),wion_config::text(wion_config::value.recovery_password));recovery=true;
 }
}
}
""")
    write('build-meta.json',json.dumps({'hostname':'wion-release'}))
    write('bridge.yaml',"""esphome:
  name: wion-release
  libraries:
    - ESP8266WebServer
    - ESP8266WiFi
  includes:
    - firmware_config.h
    - device_discovery.h
    - loader_bootstrap.h
    - bridge_secrets.h
    - bridge.h
  on_boot:
    - priority: 200
      then:
        - lambda: wion_bootstrap::setup();
    - priority: -100
      then:
        - lambda: wion_bridge::setup();
interval:
  - interval: 10ms
    then:
      - lambda: wion_bootstrap::poll(); wion_bridge::loop();
esp8266:
  board: esp01_1m
  board_flash_mode: dout
  early_pin_init: false
logger:
  baud_rate: 0
  level: WARN
wifi:
  enable_on_boot: false
  ssid: unused-release
  password: unused-release-password
  reboot_timeout: 0s
""")
    print('Building generic loaders.',flush=True)
    run(docker(p,['-m','esphome','compile','/config/bridge.yaml']),'loader-build.txt')
    run(docker(p,['/config/link_bridge.py']),'loader-link.txt')
    source=p/'Tasmota';run(['git','clone','--depth','1','--branch','v16.0.0','https://github.com/arendst/Tasmota.git',str(source)],'source-download.txt')
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip()==prepare.COMMIT,'Source revision mismatch')
    if args.tasmota_cache:prepare.seed_public_cache(args.tasmota_cache,source/'.platformio')
    for name in ('firmware_config.h','device_discovery.h'):shutil.copyfile(assets/name,source/'tasmota/include'/name)
    wifi=source/'tasmota/tasmota_support/support_wifi.ino';s=wifi.read_text();anchor='  WifiSetMode(WIFI_STA);  // Disable AP mode';require(s.count(anchor)==1,'MAC anchor changed')
    s=s.replace(anchor,anchor+'\n  wion_config::preserve_mac();');tick='void WifiCheck(uint8_t param)\n{';require(s.count(tick)==1,'Discovery anchor changed')
    s='#include "include/firmware_config.h"\n#include "include/device_discovery.h"\n'+s.replace(tick,tick+'\n  wion_discovery::poll("tasmota", wion_config::text(wion_config::value.key));');wifi.write_text(s)
    settings=source/'tasmota/tasmota_support/settings.ino';s=settings.read_text();anchor='void SettingsLoad(void) {';require(s.count(anchor)==1,'Settings guard anchor changed')
    s='#include "include/firmware_config.h"\n'+s.replace(anchor,anchor+'\n  wion_config::require_valid();')
    replacements={'SettingsUpdateText(SET_FRIENDLYNAME1, PSTR(FRIENDLY_NAME));':'friendly',
        'SettingsUpdateText(SET_DEVICENAME, PSTR(DEVICE_NAME));':'friendly','SettingsUpdateText(SET_STASSID1, PSTR(STA_SSID1));':'ssid',
        'SettingsUpdateText(SET_STAPWD1, PSTR(STA_PASS1));':'password','SettingsUpdateText(SET_HOSTNAME, WIFI_HOSTNAME);':'hostname',
        'SettingsUpdateText(SET_WEBPWD, PSTR(WEB_PASSWORD));':'web'}
    for anchor,field in replacements.items():
        require(s.count(anchor)==1,'Settings default anchor changed: '+field)
        s=s.replace(anchor,anchor.split(',')[0]+', wion_config::text(wion_config::value.'+field+'));')
    settings.write_text(s)
    (source/'platformio_override.ini').write_text('[platformio]\ndefault_envs = tasmota-lite\n[env:tasmota-lite]\nboard_build.flash_mode = dout\n')
    template=json.dumps({'NAME':'WiOn WeMo Plug','GPIO':[0,0,0,0,0,0,0,0,0,32,0,224,0,0],'FLAG':0,'BASE':18},separators=(',',':'))
    values={'MODULE':'USER_MODULE','FALLBACK_MODULE':'255','EMULATION':'EMUL_WEMO','STA_SSID1':'""','STA_PASS1':'""','STA_SSID2':'""','STA_PASS2':'""',
       'USER_TEMPLATE':json.dumps(template),'FRIENDLY_NAME':'"WiOn WeMo Plug"','DEVICE_NAME':'"WiOn WeMo Plug"','WIFI_DEFAULT_HOSTNAME':'"wion-setup"','APP_POWERON_STATE':'0','WEB_PASSWORD':'"invalid-unconfigured-image"'}
    (source/'tasmota/user_config_override.h').write_text('#pragma once\n'+''.join('#undef '+k+'\n#define '+k+' '+v+'\n' for k,v in values.items())+'\n#undef USE_EMULATION_HUE\n#undef USE_TIMERS\n#undef USE_SUNRISE\n#undef USE_RULES\n')
    print('Building generic small Tasmota.',flush=True)
    run(docker(source,['-m','platformio','run','-e','tasmota-lite','-j','2']),'tasmota-build.txt')
    shutil.copyfile(source/'.pio/build/tasmota-lite/firmware.bin',p/'tasmota.bin')
    folder=p/'firmware';folder.mkdir();manifest={'format':1,'release':'prebuilt-v1','config_size':SIZE,'tasmota_commit':prepare.COMMIT,'container':prepare.IMAGE,'images':{},'source_sha256':{n:hashlib.sha256((assets/n).read_bytes()).hexdigest() for n in ('build_release.py','firmware_config.h','bridge.h','device_discovery.h','link_bridge.py')}}
    for name in FILES:
        data=(p/name).read_bytes();require(data.count(MAGIC)==1,'Config slot not unique: '+name)
        offset=data.index(MAGIC);require(data[offset+24:offset+SIZE]==bytes(SIZE-24),'Release image contains nonzero private configuration')
        if name=='tasmota.bin':validate_final(data)
        else:validate_bridge(data,int(name[11]))
        shutil.copyfile(p/name,folder/name);manifest['images'][name]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'configuration_offset':offset}
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    shutil.copyfile(source/'LICENSE.txt',folder/'TASMOTA-LICENSE.txt')
    print('Generic release images validated at '+str(folder),flush=True)

if __name__=='__main__':main()
