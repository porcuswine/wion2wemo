"""GUI operations. Device writes always delegate to the existing checked flasher."""
import json
import uuid
import os
from pathlib import Path
import subprocess
import sys
import wion_flash as w
from plug_name import names
from private_files import private_directory, hidden_process


def asset_directory():
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))


def wsl_path(path):
    result = subprocess.run(['wsl.exe', '--exec', 'wslpath', '-a', '-u', str(Path(path).resolve())],
                            text=True, capture_output=True, check=True, **hidden_process())
    value = result.stdout.strip()
    w.require(value.startswith('/') and '\n' not in value, 'Invalid WSL path')
    return value


def build_windows(request, kit, progress):
    w.require(os.name == 'nt', 'Windows build adapter requires Windows with WSL2/Docker integration')
    w.require(not kit.exists(), 'Choose a new kit directory')
    private_directory(kit)
    worker = wsl_path(asset_directory()/'build_worker.py')
    result = subprocess.run(['wsl.exe', '--exec', 'python3', '-u', worker],
                            input=json.dumps(request), capture_output=True, text=True, **hidden_process())
    # Raw subprocess output is never forwarded: it may contain third-party diagnostics.
    progress('Build worker finished; validating its result.')
    lines = [line[len('WION_BUILT_KIT='):] for line in result.stdout.splitlines()
             if line.startswith('WION_BUILT_KIT=')]
    w.require(result.returncode == 0 and len(lines) == 1, 'Build failed. Private Linux logs are under ~/.local/share/wion2wemo; no plug was changed.')
    remote = lines[0]
    w.require(remote.startswith('/') and '\n' not in remote, 'Invalid builder output')
    export = subprocess.run(['wsl.exe', '--exec', 'python3', worker, '--export', remote, wsl_path(kit)],
                            capture_output=True, text=True, **hidden_process())
    w.require(export.returncode == 0, 'Export failed; keep the private Linux build kit for recovery')
    w.load_package(kit)
    progress('Images built and independently validated. Full Linux build retained at '+remote)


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
        request = {'model':self.model, 'mac':station_mac, 'stock_mac':self.identity['mac'],
                   'stock_host':self.stock_host, 'ssid':ssid, 'password':password}
        if plug_name is not None:request['plug_name']=friendly
        build_windows(request, kit, self.progress)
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
        w.require(self.kit is not None, 'Build or open a kit first')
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
        else:
            common = self.common(second)
            self.phase = 'blocked'
            w.main(['resume', *common, '--write', '--outlets-empty'],final_locator=final_locator)
        self.phase = 'done'
