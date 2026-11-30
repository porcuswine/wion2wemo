"""Interactive orchestration; delegates every device write to the checked converter."""
import argparse
import datetime
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import wion_flash as w


def ask(prompt, default=None):
    value = input(prompt + (f' [{default}]' if default else '') + ': ').strip()
    return value or default or ''


def confirm(prompt):
    w.require(ask(prompt + ' (type yes)') == 'yes', 'Cancelled; no automatic retry')


def run(arguments):
    result = subprocess.run([sys.executable, str(Path(__file__).with_name('wion_flash.py')), *arguments])
    w.require(result.returncode == 0, 'Step failed. Inspect the private kit/journal before continuing; do not repeat a factory upload blindly.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', help='Existing ESPHome dependency cache')
    parser.add_argument('--tasmota-cache', help='Trusted prior Tasmota .platformio public dependency cache')
    options = parser.parse_args(argv)
    print('WiOn factory → Tasmota/WeMo setup. Requires Python, Git and running Docker.')
    print('Supports reviewed RC-031W/SP-048W firmware 1.6.3 only. Keep all outlets empty.')
    print('Builds contain Wi-Fi credentials. Recovery dumps are post-loader, not pristine factory images.')
    print('A failed boot transition may need wired recovery. This command does not switch computer Wi-Fi.')
    model = ask('Model from physical label', 'RC-031W').upper()
    w.require(model in ('RC-031W', 'SP-048W'), 'Unsupported model')
    if model == 'SP-048W':
        confirm('Confirm the physical SP-048W label and that you want to convert this outdoor strip?')
    input('Connect to the factory plug hotspot/network, then press Enter. ')
    stock_host = ask('Factory plug address', '192.168.4.1')
    _, _, info = w.discover(stock_host)
    w.require(info['firmware'] == '1.6.3', 'Unsupported factory firmware')
    print(json.dumps(info, indent=2))
    station = w.mac(ask('Review and confirm destination station MAC', info.get('station_mac_candidate', info['mac'])))
    w.require(info['identity'] == 'ECO-' + station.replace(':', '')[-8:].upper(), 'Station MAC does not match factory identity')
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3)
    kit = Path(ask('New private kit directory', str(Path.home()/'.local/share/wion2wemo'/stamp))).expanduser().resolve()
    first = kit/'recovery/after-loader.bin'
    second = Path(ask('Second NEW backup file (prefer another disk)', str(kit.parent/(kit.name+'-recovery')/'after-loader.bin'))).expanduser().resolve()
    w.require(not kit.exists() and not second.exists(), 'Kit and backup must be new')
    w.require(second != first and kit not in second.parents, 'Second backup must be outside the kit')
    print('Two copies on one disk do not protect against disk failure.')
    input('Reconnect to internet access for the build, then press Enter (leave the plug powered). ')
    build = ['prepare', '--directory', str(kit), '--model', model, '--mac', station,
             '--stock-mac', info['mac'], '--stock-host', stock_host, '--target-host', 'pending.invalid']
    for name in ('cache', 'tasmota_cache'):
        if getattr(options, name):build.extend(['--'+name.replace('_','-'), getattr(options,name)])
    run(build)
    run(['check', '--package', str(kit)])
    common = ['--package', str(kit), '--backup', str(first), '--second-backup', str(second)]
    run(['convert', *common])
    print('Private kit:', kit)
    confirm('All outlets empty and ready to install the loader on this identified plug?')
    input('Reconnect to the factory plug network, then press Enter. ')
    run(['convert', *common, '--write', '--outlets-empty', '--loader-only'])
    print('Loader installed. It now joins the target Wi-Fi. Never repeat the factory upload.')
    input('Connect to a network reaching the target Wi-Fi, then press Enter. ')
    host = ask('Verified loader IP/hostname from router; match station MAC ' + station)
    w.require(re.fullmatch(r'[A-Za-z0-9.-]+', host) is not None and host != 'pending.invalid', 'Enter an actual IP/hostname, not a URL')
    path = kit/'profile-private.json'
    profile = json.loads(path.read_text())
    profile['target_host'] = host
    w.private_json(path, profile)
    print('The converter will authenticate the loader and verify chip/MAC/layout before backup/staging.')
    confirm('Outlets still empty; finish Tasmota installation?')
    run(['resume', *common, '--write', '--outlets-empty'])
    print('Finished. Test button, relay and OFF after cold power-up with empty outlets.')
    return 0
