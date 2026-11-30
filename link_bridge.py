"""Run inside the pinned ESPHome container after compiling bridge.yaml."""
from pathlib import Path
import binascii
import json
import shlex
import struct
import subprocess
p = Path('/config')
name = json.loads((p/'build-meta.json').read_text())['hostname']
e = p/'.esphome/build'/name/'.pioenvs'/name
framework = Path('/cache/arduino8266/frameworks/3.1.2-esphome.3')
linker = (framework/'tools/sdk/ld/eagle.flash.1m.ld').read_text()
if linker.count('0x40201010') != 1:
    raise RuntimeError('Unexpected framework linker layout')
(p/'slot2.ld').write_text(linker.replace('0x40201010', '0x40281010'))
commands = json.loads(subprocess.check_output(
    ['ninja', '-f', str(e/'build.ninja'), '-t', 'compdb', '-x', 'link'], cwd=e))
if len(commands) != 1:
    raise RuntimeError('Unexpected link command count')
args = shlex.split(commands[0]['command'])
args[args.index('-o')+1] = str(p/'slot2.elf')
index = args.index('-T')+1
if args[index] != 'eagle.flash.1m.ld':
    raise RuntimeError('Unexpected original link target')
args[index] = str(p/'slot2.ld')
subprocess.run(args, cwd=e, check=True)
tc = Path('/cache/arduino8266/toolchains/10.3.0-esphome.2/bin')
for bank, elf, expected in [(1, e/'firmware.elf', '40201010'),
                            (2, p/'slot2.elf', '40281010')]:
    symbols = subprocess.check_output([str(tc/'xtensa-lx106-elf-nm'), str(elf)], text=True)
    address = next(line.split()[0] for line in symbols.splitlines()
                   if line.endswith(' _irom0_text_start'))
    if address.lower() != expected:
        raise RuntimeError('Wrong loader IROM VMA')
    out = p/f'bridge-user{bank}.bin'
    subprocess.run(['python','-m','esptool','--chip','esp8266','elf2image',
                    '--version','2','--flash-mode','dout','--flash-size','1MB',
                    '--flash-freq','40m','-o',str(out),str(elf)],check=True)
    data = bytearray(out.read_bytes())
    data[2], data[3] = 0, bank
    crc = binascii.crc32(data[:-4]) & 0xFFFFFFFF
    crc = crc ^ 0xFFFFFFFF if crc & 0x80000000 else crc + 1
    data[-4:] = struct.pack('<I',crc)
    out.write_bytes(data)
