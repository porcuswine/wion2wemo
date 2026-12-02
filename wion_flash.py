#!/usr/bin/env python3
"""Factory WiOn 1.6.3 -> authenticated loader -> backed-up Tasmota conversion."""
import argparse
import base64
import binascii
import datetime
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import sys
import time
import urllib.parse
import urllib.request
from private_files import check_private, private_directory
from udp_transport import configure_udp

LIMIT = 0x7B000
FLASH = 0x100000
DISCOVERY = '<L6s32s32s32sHHBBLl64s64sH10s12s16s16s16sLLLLH30s18s18sL'


class Rejected(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def private_json(path, value):
    path = Path(path)
    private_directory(path.parent)
    if os.name == 'nt' and path.exists():
        require(check_private(path), 'Existing file has additional Windows access rules')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    if os.name != 'nt':
        os.fchmod(fd, 0o600)
    with os.fdopen(fd, 'w') as handle:
        json.dump(value, handle, indent=2)
        handle.write('\n')


def mac(value):
    clean = re.sub('[:-]', '', value).lower()
    require(bool(re.fullmatch('[0-9a-f]{12}', clean)), 'Invalid MAC address')
    return ':'.join(clean[i:i+2] for i in range(0, 12, 2))


def v1(data, pos):
    require(pos + 8 <= len(data) and data[pos] == 0xE9, 'Missing E9 image header')
    require(1 <= data[pos+1] <= 16, 'Invalid segment count')
    cur, checksum = pos + 8, 0xEF
    for _ in range(data[pos+1]):
        require(cur + 8 <= len(data), 'Truncated segment header')
        addr, size = struct.unpack_from('<II', data, cur)
        cur += 8
        require(size <= len(data) - cur, 'Truncated image segment')
        require(any(lo <= addr < hi and addr + size <= hi for lo, hi in
                    [(0x3FFE0000, 0x40000000), (0x40100000, 0x40110000),
                     (0x40200000, 0x40300000)]), 'Unexpected segment address')
        for byte in data[cur:cur+size]:
            checksum ^= byte
        cur += size
    end = (cur // 16) * 16 + 15
    require(end < len(data) and data[end] == checksum, 'Image XOR checksum mismatch')
    return end + 1


def crc8266(data):
    crc = 0xFFFFFFFF
    for byte in data:
        for bit in [128, 64, 32, 16, 8, 4, 2, 1]:
            top = bool(crc & 0x80000000) ^ bool(byte & bit)
            crc = (crc << 1) & 0xFFFFFFFF
            if top:
                crc ^= 0x04C11DB7
    return crc


def validate_final(data):
    require(8192 < len(data) <= LIMIT, 'Final image does not fit the stock staging slot')
    require(data[2] == 3, 'Final ESP8266 image must use DOUT flash mode')
    require(data[3] >> 4 == 2, 'Final image must declare 1 MiB flash')
    v1(data, 0)
    require(data[0x1000] == 0xE9, 'Expected complete eboot + application image')
    # Arduino 2.7/Tasmota stores CRC in boot padding; ESPHome 3.1 uses app metadata.
    offsets = [off for off in [0xFF8, 0x1010]
               if struct.unpack_from('<I', data, off)[0] == len(data)]
    require(len(offsets) == 1, 'Arduino full-image size mismatch')
    offset = offsets[0]
    expected = struct.unpack_from('<I', data, offset+4)[0]
    zeroed = bytearray(data)
    zeroed[offset:offset+8] = bytes(8)
    require(crc8266(zeroed) == expected, 'Arduino full-image CRC mismatch')
    v1(zeroed, 0)
    v1(zeroed, 0x1000)



def validate_bridge(data, bank):
    require(32 < len(data) <= LIMIT, 'Loader does not fit stock slot')
    require(data[:4] == bytes([0xEA, 4, 0, bank]), 'Wrong stock-bank loader header')
    addr, size = struct.unpack_from('<II', data, 8)
    require(addr == 0 and size % 16 == 0, 'Invalid loader IROM header')
    end = v1(data, 16 + size)
    require(end + 4 == len(data), 'Invalid loader image extent')
    crc = binascii.crc32(data[:-4]) & 0xFFFFFFFF
    crc = crc ^ 0xFFFFFFFF if crc & 0x80000000 else crc + 1
    require(struct.unpack_from('<I', data, end)[0] == crc, 'Loader SDK CRC mismatch')


def parse_discovery(data):
    require(len(data) == struct.calcsize(DISCOVERY), 'Not a factory WiOn discovery reply')
    values = struct.unpack(DISCOVERY, data)
    text = lambda x: x.split(b'\0', 1)[0].decode('ascii').strip()
    advertised = mac(text(values[-3]))
    reported_ip = text(values[-2])
    result = {'firmware': text(values[1]), 'identity': text(values[2]),
              'mac': advertised, 'reported_ip': reported_ip}
    if advertised.startswith('3a:2b:78:') and reported_ip == '192.168.4.1':
        result['interface'] = 'factory_setup_AP'
        result['station_mac_candidate'] = '38:' + advertised[3:]
        result['station_mac_note'] = 'Known WiOn AP/base-MAC relation; explicit --mac/--stock-mac review required'
    return result


def discover(host, timeout=6):
    ip = socket.gethostbyname(host)
    require(ipaddress.ip_address(ip).is_private, 'Use a private LAN target')
    packet = bytearray(128)
    now = datetime.datetime.now()
    struct.pack_into('<HBBL', packet, 24, now.year, now.month, now.day,
                     now.hour * 3600 + now.minute * 60 + now.second)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        configure_udp(sock)
        sock.bind(('', 8900))
        sock.settimeout(0.4)
        for port in [5888, 25]:
            sock.sendto(packet, (ip, port))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, peer = sock.recvfrom(4096)
            except socket.timeout:
                continue
            if peer[0] != ip or len(data) != struct.calcsize(DISCOVERY):
                continue
            return ip, data, parse_discovery(data)
    raise Rejected('No factory reply. Check target/network/UDP8900; do not run on ESPHome/Tasmota.')


def start_packet(discovery, bank, size):
    packet = bytearray(136)
    struct.pack_into('<IHHH', packet, 0, 328193, 0, secrets.randbelow(30000)+1, 8)
    for dest, src, length in [(10, 4, 6), (16, 10, 32), (48, 42, 32), (80, 74, 32)]:
        value = discovery[src:src+length].split(b'\0', 1)[0].strip()
        packet[dest:dest+len(value)] = value
    struct.pack_into('<I', packet, 116, int(time.time()*1000) & 0xFFFFFFFF)
    struct.pack_into('<I', packet, 124, secrets.randbits(32))
    packet[128] = bank - 1
    struct.pack_into('<I', packet, 132, size)
    return bytes(packet)


def start_ack(reply, packet):
    require(len(reply) == 128, 'Ambiguous START response: stop without sending payload')
    require(all(reply[a:b] == packet[a:b] for a, b in
                [(0, 4), (6, 8), (116, 120), (124, 128)]), 'Uncorrelated START response')
    return struct.unpack_from('<H', reply, 4)[0]


def stock_upload(ip, discovery, images, journal):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        configure_udp(sock)
        sock.settimeout(0.4)
        for bank in [2, 1]:
            image = images[bank]
            packet = start_packet(discovery, bank, len(image))
            journal('start_requested', bank=bank)
            sock.sendto(packet, (ip, 80))
            deadline, marker = time.monotonic()+6, None
            while time.monotonic() < deadline:
                try:
                    reply, peer = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                if peer[0] != ip or peer[1] != 80:
                    continue
                try:
                    marker = start_ack(reply, packet)
                except Rejected:
                    journal('ignored_uncorrelated_start_reply', bank=bank, bytes=len(reply))
                    continue
                journal('start_response', bank=bank, marker=marker)
                break
            require(marker is not None, 'START timed out: no retry and no firmware payload')
            if marker == 1:
                continue
            require(marker == 1932, 'Unexpected START marker; no payload sent')
            journal('loader_upload_started', bank=bank, sha256=digest(image))
            with socket.create_connection((ip, 1932), timeout=10) as stream:
                stream.settimeout(20)
                for off in range(0, len(image), 1024):
                    stream.sendall(image[off:off+1024])
                    time.sleep(0.025)
                reply = bytearray()
                while len(reply) < 128:
                    chunk = stream.recv(128-len(reply))
                    if not chunk:
                        break
                    reply.extend(chunk)
                require(len(reply) == 128 and struct.unpack_from('<I', reply)[0] == 328195
                        and struct.unpack_from('<H', reply, 4)[0] == 0,
                        'Loader completion ambiguous: stop; do not replay stock upload')
            journal('loader_upload_complete', bank=bank)
            return bank
    raise Rejected('Both banks explicitly rejected the upload')


class Bridge:
    def __init__(self, host, key):
        self.host, self.key = host, key
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, path, data=None, headers=None, timeout=15):
        url = 'http://' + self.host + path
        request = urllib.request.Request(url, data=data,
                    headers={'X-Wion-Key': self.key, **(headers or {})})
        with self.opener.open(request, timeout=timeout) as response:
            return response.read(FLASH + 8192)

    def info(self):
        return json.loads(self.request('/info'))


def check_bridge(info, expected_mac):
    require(info.get('bridge') == 'wion-20261128-v1', 'Unknown temporary loader')
    require(mac(info['station_mac']) == expected_mac, 'Loader MAC mismatch')
    require(info.get('chip') == 'ESP8266EX' and info.get('flash_bytes') == FLASH,
            'Actual chip/flash does not match supported hardware')
    active, stage = info.get('active_base'), info.get('stage_base')
    require((active, stage) in [(0x1000, 0x81000), (0x81000, 0x1000)], 'Unsupported slot layout')
    return active


def wait_bridge(bridge, expected_mac, timeout=150):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        try:
            info = bridge.info()
        except (OSError, ValueError):
            time.sleep(2)
            continue
        check_bridge(info, expected_mac)
        return info
    raise Rejected('Loader did not reconnect. Check destination Wi-Fi/host; use resume after fixing access.')


def save_backups(data, first, second):
    require(len(data) == FLASH, 'Incomplete flash backup')
    paths = [Path(first).expanduser().resolve(), Path(second).expanduser().resolve()]
    require(paths[0] != paths[1], 'Two distinct backup paths are required')
    for path in paths:
        private_directory(path.parent)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        require(digest(path.read_bytes()) == digest(data), 'Backup copy verification failed')
    return digest(data)


def finish(bridge, profile, images, first, second, journal, bank=None, final_locator=None):
    info = wait_bridge(bridge, profile['mac'])
    require(not info.get('stage_ready'), 'Already staged: inspect manually; no automatic commit')
    backup = bridge.request('/backup', timeout=90)
    info = bridge.info()
    active = check_bridge(info, profile['mac'])
    require(info.get('backup_complete') and info.get('backup_sha256') == digest(backup),
            'Device/local backup hashes do not match')
    active_bank = 1 if active == 0x1000 else 2
    require(bank is None or bank == active_bank, 'Active loader bank mismatch')
    require(backup[active:active+len(images[active_bank])] == images[active_bank],
            'Backup loader image does not match prepared package')
    sha = save_backups(backup, first, second)
    journal('backup_verified', sha256=sha, qualification='Post-loader full dump; not pristine factory flash')
    image = images['tasmota']
    boundary = 'Wion-' + secrets.token_hex(16)
    data = ('--'+boundary+'\r\nContent-Disposition: form-data; name="firmware"; '
            'filename="firmware.bin"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
    data += image + ('\r\n--'+boundary+'--\r\n').encode()
    result = bridge.request('/stage', data=data, headers={
        'Content-Type': 'multipart/form-data; boundary='+boundary,
        'X-Image-Size': str(len(image)), 'X-Image-SHA256': digest(image)}, timeout=90)
    require(result == b'staged and verified', 'Stage response rejected')
    info = bridge.info()
    check_bridge(info, profile['mac'])
    require(info.get('stage_ready') and info.get('stage_sha256') == digest(image)
            and info.get('received') == len(image), 'Staged image readback mismatch')
    journal('stage_verified', sha256=digest(image))
    journal('commit_requested')
    result = bridge.request('/commit', data=b'', headers={'X-Backup-SHA256': sha}, timeout=20)
    require(result == b'boot committed; staged copy will run on reset', 'Commit response ambiguous')
    journal('commit_acknowledged')
    verify_tasmota(profile, journal, locator=final_locator)


def verify_tasmota(profile, journal, timeout=150, locator=None):
    host = profile['target_host']
    auth = base64.b64encode(('admin:'+profile['web_password']).encode()).decode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        if locator is not None:
            try:host=locator(profile)
            except (OSError,Rejected):
                time.sleep(1);continue
        try:
            url = 'http://'+host+'/cm?'+urllib.parse.urlencode({'cmnd':'Status 5'})
            req = urllib.request.Request(url, headers={'Authorization':'Basic '+auth,
                                                       'Referer':'http://'+host+'/'})
            with opener.open(req, timeout=8) as response:
                info = json.load(response)['StatusNET']
        except (OSError, ValueError, KeyError):
            time.sleep(2)
            continue
        require(mac(info['Mac']) == profile['mac'], 'Final Tasmota MAC mismatch')
        profile['target_host']=host
        journal('tasmota_verified', ip=info['IPAddress'], mac=info['Mac'])
        return
    raise Rejected('No verified Tasmota response yet. Check target network; do not replay stock conversion.')


def load_package(directory):
    directory = Path(directory).expanduser().resolve()
    path = directory/'profile-private.json'
    require(path.is_file() and check_private(path),
            'Profile must exist and be private to its owner (POSIX mode 600 or restricted Windows ACL)')
    profile = json.loads(path.read_text())
    require(profile['schema'] == 1 and profile['model'] in ['RC-031W', 'SP-048W'], 'Unsupported package')
    profile['mac'] = mac(profile['mac'])
    require(profile['stock_firmware'] == '1.6.3', 'Only reviewed stock 1.6.3 is supported')
    require(re.fullmatch(r'[A-Za-z0-9.-]+', profile['target_host']) is not None,
            'Target host must be an IP or hostname without URL/path')
    images = {}
    for key, filename in [(1, 'bridge-user1.bin'), (2, 'bridge-user2.bin'), ('tasmota', 'tasmota.bin')]:
        data = (directory/filename).read_bytes()
        require(digest(data) == profile['images'][filename]['sha256'], 'Image hash mismatch: '+filename)
        if isinstance(key, int):
            validate_bridge(data, key)
        else:
            validate_final(data)
        images[key] = data
    return directory, profile, images


def main(argv=None, final_locator=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'setup':
        from wizard import main as setup
        return setup(argv[1:])
    if argv and argv[0] == 'prepare':
        import subprocess
        return subprocess.call([sys.executable, str(Path(__file__).with_name('prepare.py')), *argv[1:]])
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('setup', help='Interactive identify, Wi-Fi prompts, build and guided flash')
    sub.add_parser('prepare', help='Build images for a chosen device and destination Wi-Fi')
    inspect = sub.add_parser('inspect', help='Read-only factory identification')
    inspect.add_argument('--host', required=True)
    for name in ['convert', 'resume', 'check']:
        cmd = sub.add_parser(name, help={'convert':'Factory conversion; dry-run unless --write',
                 'resume':'Continue only from authenticated temporary loader',
                 'check':'Validate prepared images offline; no device traffic'}[name])
        cmd.add_argument('--package', required=True)
        if name == 'convert':
            cmd.add_argument('--loader-only', action='store_true',
                             help='Stop after loader install for a destination-network handoff; continue with resume')
        if name != 'check':
            cmd.add_argument('--write', action='store_true')
            cmd.add_argument('--outlets-empty', action='store_true')
            cmd.add_argument('--backup', required=True)
            cmd.add_argument('--second-backup', required=True)
    args = parser.parse_args(argv)
    if args.action == 'inspect':
        _, _, info = discover(args.host)
        print(json.dumps(info, indent=2))
        return 0
    directory, profile, images = load_package(args.package)
    print(json.dumps({'model':profile['model'], 'mac':profile['mac'],
                      'target_host':profile['target_host'], 'image_checks':'passed',
                      'tasmota_bytes':len(images['tasmota'])}))
    if args.action == 'check':
        return 0
    if not args.write:
        print('DRY RUN: no network traffic or device writes. Add --write --outlets-empty to execute.')
        return 0
    require(args.outlets_empty, 'Confirm empty outlets with --outlets-empty')
    require(profile.get('deployment_allowed') is True, 'Package is not marked for deployment')
    # Check destinations before touching the stock bootloader.
    first, second = [Path(p).expanduser().resolve() for p in [args.backup, args.second_backup]]
    require(first != second and not first.exists() and not second.exists(), 'Use two new, distinct backup paths')
    for p in [first, second]:
        private_directory(p.parent)
        require(os.access(p.parent, os.W_OK), 'Backup destination not writable')
    entries = []
    path = directory/('journal-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)+'.json')
    def journal(phase, **values):
        entries.append({'time':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        'phase':phase, **values})
        private_json(path, entries)
        print(phase, flush=True)
    bank = None
    if args.action == 'convert':
        ip, raw, info = discover(profile['stock_host'])
        require(info['mac'] == mac(profile.get('stock_mac', profile['mac'])) and info['firmware'] == profile['stock_firmware']
                and info['identity'] == profile['stock_identity'],
                'Live factory identity/version mismatch. Expected '+json.dumps({k:profile.get(k) for k in ('stock_host','stock_mac','stock_firmware','stock_identity')})+
                '; observed '+json.dumps(info)+'. No firmware sent. Use the checked factory-address recovery before START.')
        journal('factory_verified', **info)
        bank = stock_upload(ip, raw, images, journal)
        if args.loader_only:
            journal('loader_installed_pause', bank=bank)
            print('Loader installed. Reconnect to destination network, correct target_host if needed, then resume.')
            return 0
    finish(Bridge(profile['target_host'], profile['bridge_key']), profile,
           images, first, second, journal, bank, final_locator=final_locator)
    private_json(directory/'profile-private.json',profile)
    print('Tasmota verified. Backups are post-loader, not pristine factory dumps. Test the physical outlet/button.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (Rejected, OSError, ValueError, KeyError, EOFError, KeyboardInterrupt) as error:
        # Exception URLs/response bodies may contain credentials; do not dump them.
        if isinstance(error, Rejected):
            print('STOP: '+str(error), file=sys.stderr)
        else:
            print('STOP: '+type(error).__name__+'; check local network/files and journal. No automatic retry.', file=sys.stderr)
        raise SystemExit(1)
