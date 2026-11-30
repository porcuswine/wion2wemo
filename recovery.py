"""Offline analysis/candidate construction only. Never connects to or flashes a plug."""
import argparse
import json
from pathlib import Path
import struct
from functools import reduce
import operator
import wion_flash as w
from private_files import private_directory

# Boot 1.2 code from reviewed devices. Its decoded branches select one of
# the FD/FE parameter records using FF000[0], then use record[0] low nibble.
BOOT_SHA256 = '6581554717bfe2b0511889eb1a489b917067392f99e2efc6f27dc6ae39f1c668'
STOCK_BANK_SHA256 = '7b96c7480e71cf5b59afc5b05c5ce8a5f9864130fc2b7403424d8faa06df9f07'


def analyze(data, expected_sha256):
    w.require(len(data) == w.FLASH and w.digest(data) == expected_sha256, 'Recovery dump size/hash mismatch')
    w.require(w.digest(data[:4096]) == BOOT_SHA256, 'Unknown bootloader; do not apply selector assumptions')
    w.v1(data, 0)
    bank = data[0x81000:0xfc000]
    w.require(bank[:4] == bytes([0xea,4,0,2]), 'Original bank2 header missing')
    irom_size = struct.unpack_from('<I', bank, 12)[0]
    end = w.v1(bank, 16+irom_size)+4
    w.validate_bridge(bank[:end], 2)
    # Do not mistake a second temporary loader for original WiOn firmware.
    w.require(w.digest(bank) == STOCK_BANK_SHA256,
              'Preserved bank is not the reviewed factory 1.6.3 bank')
    w.require(struct.unpack_from('<I', data, 0xff004)[0] == 0x55aa55aa, 'Unknown SDK parameter checksum scheme')
    for index, base in enumerate((0xfd000,0xfe000)):
        length=struct.unpack_from('<I',data,0xff00c+4*index)[0]
        expected=struct.unpack_from('<I',data,0xff014+4*index)[0]
        w.require(length == 32 and reduce(operator.xor,data[base:base+length],0xef)==expected,
                  'SDK parameter record checksum mismatch')
    selector = data[0xff000]
    parameter = 0xfd000 if selector == 0 else 0xfe000
    record = data[parameter:parameter+8]
    w.require(record[1] == 2 and record[0] & 15 in (0,1), 'Unsupported boot record state')
    return {'dump_sha256':expected_sha256, 'bytes':len(data), 'boot_sha256':BOOT_SHA256,
            'original_bank':2, 'bank_base':0x81000, 'bank_image_bytes':end,
            'bank_image_sha256':w.digest(bank[:end]), 'active_parameter_sector':parameter,
            'selected_bank':(record[0]&15)+1, 'boot_record_status':record[1],
            'qualification':'Original bank preserved inside a post-loader dump; not a pristine factory dump.',
            'candidate_status':'Offline only. Physical stock boot and factory reset not verified.'}


def candidate(data, expected_sha256):
    report=analyze(data,expected_sha256)
    output=bytearray(data)
    # Remove only the installed bank1 loader. Keep bank2, device data/calibration
    # and all other saved bytes. Select stock bank2 in both redundant records.
    output[0x1000:0x7c000]=bytes([255])*0x7b000
    for base in (0xfd000,0xfe000):
        w.require(output[base+1] == 2, 'Both boot parameter records must be stable')
        output[base]=(output[base]&0xf0)|1
        index=0 if base==0xfd000 else 1
        checksum=reduce(operator.xor,output[base:base+32],0xef)
        struct.pack_into('<I',output,0xff014+4*index,checksum)
    w.require(output[0x81000:0xfc000] == data[0x81000:0xfc000], 'Stock bank changed')
    w.require(output[:4096] == data[:4096], 'Bootloader changed')
    # Re-run all image/SDK checks and independently resolve the new selection.
    checked=analyze(output,w.digest(output))
    w.require(checked['selected_bank']==2, 'Candidate does not select original bank2')
    report['candidate_sha256']=w.digest(output)
    report['changes']='Erase bank1 loader range1000..7bfff; select bank2 atFD000/FE000; update both SDK parameter checksums atFF014/FF018. All other bytes retained.'
    return bytes(output),report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup',required=True)
    parser.add_argument('--sha256',required=True,help='Expected hash from original verified receipt')
    parser.add_argument('--candidate',help='New private output file, for offline review only')
    args=parser.parse_args()
    data=Path(args.backup).read_bytes()
    if args.candidate:
        output,report=candidate(data,args.sha256)
        destination=Path(args.candidate).expanduser().resolve()
        w.require(not any((p/'.git').exists() for p in (destination.parent,*destination.parents)), 'Keep firmware outside Git')
        private_directory(destination.parent)
        import os
        fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as handle:handle.write(output)
        w.require(w.digest(destination.read_bytes())==report['candidate_sha256'],'Saved candidate mismatch')
    else:report=analyze(data,args.sha256)
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    try:main()
    except (w.Rejected,OSError,ValueError,struct.error) as error:
        print('STOP: '+(str(error) if isinstance(error,w.Rejected) else type(error).__name__))
        raise SystemExit(1)
