"""Synthetic offline checks; no firmware fixture or network operation."""
import operator
from functools import reduce
import struct
import unittest
from unittest.mock import patch
import recovery as r
import wion_flash as w
from test_wion_flash import e9, bridge


class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.data=bytearray([255])*w.FLASH
        self.data[:64]=e9()
        bank=bridge(2);self.data[0x81000:0x81000+len(bank)]=bank
        for base in (0xfd000,0xfe000):self.data[base:base+2]=bytes([0,2])
        self.data[0xff000]=0
        struct.pack_into('<I',self.data,0xff004,0x55aa55aa)
        for index,base in enumerate((0xfd000,0xfe000)):
            struct.pack_into('<I',self.data,0xff00c+4*index,32)
            struct.pack_into('<I',self.data,0xff014+4*index,reduce(operator.xor,self.data[base:base+32],0xef))
        self.boot=patch.object(r,'BOOT_SHA256',w.digest(self.data[:4096]));self.boot.start();self.addCleanup(self.boot.stop)
        self.bank=patch.object(r,'STOCK_BANK_SHA256',w.digest(self.data[0x81000:0xfc000]));self.bank.start();self.addCleanup(self.bank.stop)

    def test_candidate_preserves_boot_stock_and_updates_both_checksums(self):
        original=bytes(self.data)
        output,report=r.candidate(original,w.digest(original))
        self.assertEqual(output[:4096],original[:4096])
        self.assertEqual(output[0x81000:0xfc000],original[0x81000:0xfc000])
        self.assertEqual(output[0x1000:0x7c000],bytes([255])*0x7b000)
        for index,base in enumerate((0xfd000,0xfe000)):
            self.assertEqual(output[base]&15,1)
            self.assertEqual(struct.unpack_from('<I',output,0xff014+4*index)[0],
                             reduce(operator.xor,output[base:base+32],0xef))
        changed={i for i,(old,new) in enumerate(zip(original,output)) if old!=new}
        self.assertTrue(changed <= {0xfd000,0xfe000,0xff014,0xff018})
        self.assertEqual(r.analyze(output,w.digest(output))['selected_bank'],2)

    def test_dump_hash_mismatch_stops(self):
        with self.assertRaises(w.Rejected):r.analyze(self.data,'0'*64)

    def test_sdk_parameter_corruption_stops_even_with_updated_dump_hash(self):
        self.data[0xfd004]^=1
        with self.assertRaisesRegex(w.Rejected,'checksum'):r.candidate(self.data,w.digest(self.data))

    def test_unrecognized_bootloader_stops(self):
        self.data[20]^=1
        with self.assertRaisesRegex(w.Rejected,'bootloader'):r.analyze(self.data,w.digest(self.data))
