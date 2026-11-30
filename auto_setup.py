"""End-to-end Windows workflow: factory hotspot → stock provisioning → build/flash."""
import ipaddress
from pathlib import Path
import subprocess
import factory_network as network
import device_locator
from gui_backend import Session
from private_files import hidden_process
from windows_wifi import NativeWifi
import wion_flash as w
from plug_name import names


def build_preflight():
    checks=[['wsl.exe','--exec','python3','-c','import sys;sys.exit(sys.version_info<(3,10))'],
            ['wsl.exe','--exec','git','--version'],['wsl.exe','--exec','docker','info','--format','{{.OSType}}']]
    for command in checks:
        result=subprocess.run(command,capture_output=True,text=True,**hidden_process())
        w.require(result.returncode==0,'Build runtime is not ready. Install WSL2/Python/Git and enable Docker Desktop integration before converting.')
    w.require(result.stdout.strip()=='linux','Docker must use Linux containers')


def find_factory(selected=None,progress=print,wifi_factory=NativeWifi):
    wifi=wifi_factory();original=None;changed=False
    try:
        original=wifi.snapshot();progress('Looking for factory WiOn plugs…')
        choices=wifi.scan()
        w.require(bool(choices),'No factory WiOn hotspot found. Power the plug and put it in factory pairing mode.')
        names=[x['ssid'] for x in choices]
        if selected is None and len(names)>1:return {'choices':choices,'needs_selection':True}
        ssid=selected or names[0];w.require(ssid in names,'Selected plug hotspot is no longer visible')
        progress('Connecting to '+ssid+'…');changed=True;wifi.connect(ssid)
        local,index=wifi.factory_link();_,_,info=network.discover(local,index,ssid,'192.168.4.1')
        station=info.get('station_mac_candidate',info['mac'])
        w.require(info['identity']=='ECO-'+w.mac(station).replace(':','')[-8:].upper(),'Factory hotspot and device identity disagree')
        return {'choices':choices,'needs_selection':False,'factory_ssid':ssid,'info':info,'station_mac':station,
                'interface_guid':bytes(wifi.guid).hex(),'adapter':wifi.description,'original_ssid':original['ssid'] if original and not original['ssid'].startswith('ECO-') else ''}
    finally:
        try:
            if changed:wifi.restore(original)
        finally:wifi.close()


class AutomaticSetup:
    def __init__(self,device,progress=print,wifi_factory=NativeWifi,session_factory=Session,preflight=build_preflight):
        self.device=device;self.progress=progress;self.wifi_factory=wifi_factory
        self.session_factory=session_factory;self.preflight=preflight

    def run(self,model,ssid,password,repeat,kit,second,empty,plug_name=None):
        names(plug_name,self.device['station_mac'])
        w.require(empty,'Confirm that every outlet is empty')
        w.require(model in ('RC-031W','SP-048W'),'Unsupported model')
        w.require(password==repeat,'Wi-Fi passwords differ')
        w.require(1<=len(ssid.encode())<=32 and 8<=len(password.encode())<=63,'Enter a valid Wi-Fi name and WPA2 password')
        kit=Path(kit).expanduser().resolve()
        w.require(not kit.exists(),'Choose a new private kit folder')
        w.require(not any((p/'.git').exists() for p in (kit,*kit.parents)),'Keep private kits outside Git')
        self.progress('Checking the build runtime…');self.preflight()
        wifi=self.wifi_factory(bytes.fromhex(self.device['interface_guid']))
        original=None;captured=False;session=self.session_factory(self.progress);restored=False
        try:
            original=wifi.snapshot();captured=True
            self.progress('Checking the target Wi-Fi password…');wifi.connect(ssid,password);wifi.lan_link()
            target_connection=wifi.snapshot()
            if original and original['ssid']==self.device['factory_ssid']:original=target_connection
            build_connection=target_connection if original is None or original['ssid'].startswith('ECO-') else original
            self.progress('Preparing the internet connection for the image build…');wifi.restore(build_connection)
            session.identity=self.device['info'];session.model=model;session.stock_host='192.168.4.1';session.phase='identified'
            self.progress('Building and validating private images…')
            session.build(kit,self.device['station_mac'],ssid,password,repeat,plug_name=plug_name)
            self.progress('Reconnecting to the factory plug…');wifi.connect(self.device['factory_ssid'])
            local,index=wifi.factory_link()
            self.progress('Putting the stock plug on the target Wi-Fi…')
            network.provision(local,index,self.device['factory_ssid'],ssid,password)
            self.progress('Joining the target Wi-Fi and finding the stock plug…');wifi.connect(ssid,password)
            local,mask,index=wifi.lan_link();broadcast=str(ipaddress.ip_interface(local+'/'+mask).network.broadcast_address)
            host,_,info=network.discover(local,index,self.device['factory_ssid'],broadcast,timeout=35)
            w.require(w.mac(info['mac'])==w.mac(self.device['station_mac']),'Provisioned stock station MAC mismatch')
            profile=session.load(kit);profile['stock_host']=host;profile['stock_mac']=info['mac'];profile['target_host']=host
            w.private_json(kit/'profile-private.json',profile);session.load(kit)
            self.progress('Installing the checked temporary loader…');session.install_loader(second,empty)
            self.progress('Finding the authenticated loader automatically…')
            profile=session.load(kit);local,mask,index=wifi.lan_link()
            loader=device_locator.locate(local,mask,index,'loader',profile,timeout=120)
            def final_locator(current):
                address,netmask,interface=wifi.lan_link(timeout=5)
                return device_locator.locate(address,netmask,interface,'tasmota',current,timeout=4)
            self.progress('Verifying recovery copies and installing Tasmota…')
            session.finish(loader,second,empty,final_locator=final_locator)
            self.progress('Tasmota identity verified. Restoring the computer connection…')
        finally:
            try:
                if captured:wifi.restore(original);restored=True
            except Exception:
                self.progress('The plug operation stopped/completed, but the original computer Wi-Fi could not be restored. Its temporary active profile was retained.')
            finally:
                try:wifi.close()
                except Exception:self.progress('Temporary Wi-Fi profile cleanup could not finish; original profiles were not deleted.')
        return {'verified':session.phase=='done','computer_network_restored':restored,'kit':str(kit)}
