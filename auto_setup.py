"""End-to-end Windows workflow: factory hotspot → stock provisioning → build/flash."""
import ipaddress
from pathlib import Path
import factory_network as network
import device_locator
from gui_backend import Session
from windows_wifi import NativeWifi
import wion_flash as w
from plug_name import names
import prebuilt


def firmware_preflight():
    prebuilt.check_templates()


def find_factory(selected=None,progress=print,wifi_factory=NativeWifi,target_ssid=None,password=None):
    wifi=wifi_factory();original=None;changed=False
    try:
        original=wifi.snapshot();progress('Looking for WiOn setup hotspots…')
        choices=wifi.scan()
        if choices:
            labels=[x['ssid'] for x in choices]
            if len(labels)>1 and selected not in labels:return {'choices':choices,'needs_selection':True}
            ssid=selected if selected in labels else labels[0]
            progress('Connecting to '+ssid+'…');changed=True;wifi.connect(ssid)
            local,index=wifi.factory_link();host,_,info=network.discover(local,index,ssid,'192.168.4.1')
            station=info.get('station_mac_candidate',info['mac'])
            w.require(info['identity']=='ECO-'+w.mac(station).replace(':','')[-8:].upper(),'Factory hotspot and device identity disagree')
            result={'mode':'hotspot','factory_ssid':ssid,'selection':ssid,'info':info,'station_mac':station,'stock_host':host}
        else:
            ssid=target_ssid or (original['ssid'] if original and not original['ssid'].startswith('ECO-') else '')
            w.require(bool(ssid),'No setup hotspot found. Enter the plug Wi-Fi name and password, then click Find plug to search that network.')
            if not original or original['ssid']!=ssid:
                w.require(bool(password),'Enter the target Wi-Fi password so the app can look for an already connected plug.')
                progress('Looking on '+ssid+' for a plug already connected to Wi-Fi…');changed=True;wifi.connect(ssid,password)
            else:progress('Looking on '+ssid+' for a plug already connected to Wi-Fi…')
            local,mask,index=wifi.lan_link();broadcast=str(ipaddress.ip_interface(local+'/'+mask).network.broadcast_address)
            devices=network.discover_all(local,index,broadcast)
            w.require(bool(devices),'No stock WiOn plug answered on this Wi-Fi. Enter its network name/password and try Find plug again. Local device communication must be allowed.')
            choices=[{'ssid':x['info']['identity']+' (on '+ssid+')','identity':x['info']['identity'],'device':x} for x in devices]
            matching=[x for x in choices if selected in (x['ssid'],x['identity'])]
            if len(choices)>1 and not matching:return {'choices':choices,'needs_selection':True}
            choice=matching[0] if matching else choices[0];found=choice['device'];info=found['info']
            result={'mode':'lan','factory_ssid':info['identity'],'selection':choice['ssid'],'info':info,
                    'station_mac':info['mac'],'stock_host':found['host'],'lan_ssid':ssid}
        return {**result,'choices':choices,'needs_selection':False,'interface_guid':bytes(wifi.guid).hex(),
                'adapter':wifi.description,'original_ssid':original['ssid'] if original and not original['ssid'].startswith('ECO-') else ''}
    finally:
        try:
            if changed:wifi.restore(original)
        finally:wifi.close()


class AutomaticSetup:
    def __init__(self,device,progress=print,wifi_factory=NativeWifi,session_factory=Session,preflight=firmware_preflight):
        self.device=device;self.progress=progress;self.wifi_factory=wifi_factory
        self.session_factory=session_factory;self.preflight=preflight

    def run(self,model,ssid,password,repeat,kit,second,empty,plug_name=None):
        names(plug_name,self.device['station_mac'])
        w.require(empty,'Confirm that every outlet is empty')
        w.require(model in ('RC-031W','SP-048W'),'Choose the model printed on the plug label')
        w.require(password==repeat,'Wi-Fi passwords differ')
        w.require(1<=len(ssid.encode())<=32 and 8<=len(password.encode())<=63,'Enter a valid Wi-Fi name and WPA2 password')
        on_lan=self.device.get('mode')=='lan'
        if on_lan:w.require(ssid==self.device['lan_ssid'],'Use the Wi-Fi where this plug was found, then find it again if the network changes.')
        kit=Path(kit).expanduser().resolve()
        w.require(not kit.exists(),'Choose a new private kit folder')
        w.require(not any((p/'.git').exists() for p in (kit,*kit.parents)),'Keep private kits outside Git')
        self.progress('Checking bundled firmware…');self.preflight()
        wifi=self.wifi_factory(bytes.fromhex(self.device['interface_guid']))
        original=None;captured=False;session=self.session_factory(self.progress);restored=False
        try:
            original=wifi.snapshot();captured=True
            self.progress('Checking the target Wi-Fi password…');wifi.connect(ssid,password);wifi.lan_link()
            target_connection=wifi.snapshot()
            if original and original['ssid']==self.device['factory_ssid']:original=target_connection
            if on_lan:
                local,mask,index=wifi.lan_link();broadcast=str(ipaddress.ip_interface(local+'/'+mask).network.broadcast_address)
                self.progress('Verifying the plug already connected to your Wi-Fi…')
                host,_,info=network.discover(local,index,self.device['factory_ssid'],broadcast,timeout=20)
                w.require(w.mac(info['mac'])==w.mac(self.device['station_mac']),'Connected stock station MAC mismatch')
            session.identity=info if on_lan else self.device['info'];session.model=model
            session.stock_host=host if on_lan else '192.168.4.1';session.phase='identified'
            self.progress('Preparing your plug settings…')
            session.build(kit,self.device['station_mac'],ssid,password,repeat,plug_name=plug_name)
            if not on_lan:
                self.progress('Reconnecting to the factory plug…');wifi.connect(self.device['factory_ssid'])
                local,index=wifi.factory_link()
                self.progress('Putting the stock plug on the target Wi-Fi…')
                network.provision(local,index,self.device['factory_ssid'],ssid,password)
                self.progress('Joining the target Wi-Fi and finding the stock plug…');wifi.connect(ssid,password)
                local,mask,index=wifi.lan_link();broadcast=str(ipaddress.ip_interface(local+'/'+mask).network.broadcast_address)
                host,_,info=network.discover(local,index,self.device['factory_ssid'],broadcast,timeout=60)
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
