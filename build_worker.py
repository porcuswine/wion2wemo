"""Linux build worker; reads secrets on stdin, never as command arguments."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import uuid
import prepare
from wion_flash import require, load_package

ARTIFACTS = ('profile-private.json', 'bridge-user1.bin', 'bridge-user2.bin', 'tasmota.bin')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', nargs=2, metavar=('KIT', 'DESTINATION'))
    args = parser.parse_args()
    if args.export:
        source, destination = map(Path, args.export)
        load_package(source)
        require(destination.is_dir(), 'Destination must already be secured by the Windows app')
        require(not any((destination/n).exists() for n in ARTIFACTS), 'Do not overwrite an exported kit')
        for name in ARTIFACTS:
            shutil.copyfile(source/name, destination/name)
        return
    request = json.load(sys.stdin)
    root = Path.home()/'.local/share/wion2wemo'
    kit = root/('gui-'+uuid.uuid4().hex)
    prepare.main(['--directory', str(kit), '--model', request['model'], '--mac', request['mac'],
                  '--stock-mac', request['stock_mac'], '--stock-host', request['stock_host'],
                  '--target-host', 'pending.invalid',
                  *(['--name', request['plug_name']] if request.get('plug_name') is not None else [])],
                 credentials=(request['ssid'], request['password']))
    print('WION_BUILT_KIT='+str(kit), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('Build/export stopped. Inspect the private build logs; no device was flashed.', file=sys.stderr)
        raise SystemExit(1)
