"""GUI operations. Device writes always delegate to the existing checked flasher."""
import json
import datetime
import uuid
from pathlib import Path
import wion_flash as w
from plug_name import names
import prebuilt


class Session:
    def __init__(self, progress=print):
        self.progress = progress
        self.identity = None
        self.model = None
        self.stock_host = None
        self.kit = None
        self.phase = 'new'

    def identify(self, host, model):
        w.require(self.kit is None, 'Start a new app session to identify another plug')
        w.require(model in ('RC-031W', 'SP-048W'), 'Unsupported model')
        _, _, info = w.discover(host)
        w.require(info['firmware'] == '1.6.3', 'Unsupported factory firmware')
        self.identity, self.model, self.stock_host = info, model, host
        self.phase = 'identified'
        return info

    def build(self, kit, station_mac, ssid, password, repeat, plug_name=None):
        w.require(self.phase == 'identified', 'Identify the factory plug first')
        station_mac = w.mac(station_mac)
        friendly, _ = names(plug_name, station_mac)
        w.require(self.identity['identity'] == 'ECO-'+station_mac.replace(':', '')[-8:].upper(), 'Station MAC and factory identity differ')
        w.require(1 <= len(ssid.encode()) <= 32 and 8 <= len(password.encode()) <= 63, 'Enter a valid Wi-Fi name and WPA2 password')
        w.require(password == repeat, 'Wi-Fi passwords differ')
        kit = Path(kit).expanduser().resolve()
        w.require(not any((p/'.git').exists() for p in (kit, *kit.parents)), 'Keep private kits outside a Git checkout')
        request = {'model':self.model, 'mac':station_mac, 'stock_mac':self.identity['mac'], 'stock_identity':self.identity['identity'],
                   'stock_host':self.stock_host, 'ssid':ssid, 'password':password}
        if plug_name is not None:request['plug_name']=friendly
        prebuilt.create_kit(request, kit, self.progress)
        self.load(kit)

    def load(self, kit):
        directory, profile, _ = w.load_package(kit)
        events = [e for p in directory.glob('journal-*.json') for e in json.loads(p.read_text())]
        phases = {e['phase'] for e in events}
        # A possibly interrupted upload must never be silently repeated.
        self.phase = ('verify' if 'commit_requested' in phases else
                      'loader' if ('start_requested' in phases or 'loader_upload_started' in phases) else 'ready')
        state = directory/'gui-state.json'
        if state.exists() and json.loads(state.read_text()).get('factory_write_attempted'):
            if self.phase == 'ready':
                self.phase = 'loader'
        self.kit = directory
        return profile

    def check_factory_address(self, host):
        w.require(self.kit is not None, 'Open the existing kit first')
        directory, profile, _ = w.load_package(self.kit)
        events = [e for p in directory.glob('journal-*.json') for e in json.loads(p.read_text())]
        w.require(all(e['phase'] == 'factory_verified' for e in events),
                  'A firmware START or later/unknown event is recorded. Keep the kit; do not repeat factory installation.')
        ip, _, info = w.discover(host)
        expected_macs = {w.mac(profile['mac']), w.mac(profile.get('stock_mac', profile['mac']))}
        w.require(w.mac(info['mac']) in expected_macs and info['firmware'] == profile['stock_firmware']
                  and info['identity'] == profile['stock_identity'],
                  'Factory check rejected: this address does not match the kit device and firmware.')
        state_path = directory/'gui-state.json'
        old_state = json.loads(state_path.read_text()) if state_path.exists() else {}
        w.private_json(directory/('factory-address-check-'+uuid.uuid4().hex+'.json'),
                       {'previous_host':profile['stock_host'], 'previous_stock_mac':profile.get('stock_mac'),
                        'observed':info, 'resolved_host':ip, 'firmware_commands_sent':False,
                        'previous_gui_attempt_flag':bool(old_state.get('factory_write_attempted')),
                        'journal_events_before_check':[e['phase'] for e in events]})
        profile['stock_host'], profile['stock_mac'] = ip, w.mac(info['mac'])
        w.private_json(directory/'profile-private.json', profile)
        old_state.update({'factory_write_attempted':False, 'factory_checked_before_start':True})
        w.private_json(state_path, old_state)
        self.phase = 'ready'
        return profile

    def common(self, second):
        w.require(self.kit is not None, 'Prepare settings or open a kit first')
        second = Path(second).expanduser().resolve()
        first = self.kit/'recovery/after-loader.bin'
        w.require(second != first and self.kit not in second.parents, 'Second backup must be outside this kit')
        return ['--package', str(self.kit), '--backup', str(first), '--second-backup', str(second)]

    def install_loader(self, second, empty):
        w.require(self.phase == 'ready' and empty, 'Confirm empty outlets and a newly built factory kit')
        common = self.common(second)
        w.private_json(self.kit/'gui-state.json', {'factory_write_attempted':True})
        self.phase = 'blocked'
        w.main(['convert', *common, '--write', '--outlets-empty', '--loader-only'])
        self.phase = 'loader'

    def finish(self, host, second, empty, final_locator=None):
        w.require(self.phase in ('loader', 'verify') and empty, 'Loader handoff and empty outlets must be confirmed')
        _, profile, _ = w.load_package(self.kit)
        w.require(host != 'pending.invalid' and bool(w.re.fullmatch(r'[A-Za-z0-9.-]+', host)), 'Enter the router-verified loader address')
        profile['target_host'] = host
        w.private_json(self.kit/'profile-private.json', profile)
        if self.phase == 'verify':
            # A previous boot commit can only be checked, never repeated automatically.
            w.verify_tasmota(profile, lambda phase, **values:self.progress(phase))
            w.private_json(self.kit/'profile-private.json',profile)
            w.private_json(self.kit/('journal-'+uuid.uuid4().hex+'.json'),
                           [{'phase':'tasmota_verified','ip':profile['target_host'],'mac':profile['mac'],
                             'time':datetime.datetime.now(datetime.timezone.utc).isoformat()}])
        else:
            common = self.common(second)
            self.phase = 'blocked'
            w.main(['resume', *common, '--write', '--outlets-empty'],final_locator=final_locator)
        self.phase = 'done'


def check_preflash_retry(kit,station_mac):
    directory,profile,_=w.load_package(kit)
    w.require(profile['mac']==w.mac(station_mac),'Existing kit belongs to another plug; preserve it and select a new folder in Advanced.')
    events=[e for file in directory.glob('journal-*.json') for e in json.loads(file.read_text())]
    state=directory/'gui-state.json'
    attempted=state.exists() and bool(json.loads(state.read_text()).get('factory_write_attempted'))
    w.require(not attempted and all(e.get('phase')=='factory_verified' for e in events),
              'This kit may have attempted firmware installation. Keep it and use Advanced recovery; no fresh conversion was started.')
    return True
