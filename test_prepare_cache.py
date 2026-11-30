"""Cache reuse must never copy the old device's settings or firmware."""
from pathlib import Path
import tempfile
import unittest
import prepare
import wion_flash as w


class TestCache(unittest.TestCase):
    def test_only_public_tool_directories_are_copied(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'old';destination=Path(folder)/'new/.platformio'
            for name in ('packages','platforms'):
                (source/name).mkdir(parents=True);(source/name/'public.txt').write_text('public dependency')
            (source/'user_config_override.h').write_text('synthetic old private input')
            (source/'firmware.bin').write_bytes(b'not a firmware fixture')
            prepare.seed_public_cache(source,destination)
            self.assertEqual({p.name for p in destination.iterdir()},{'packages','platforms'})
            self.assertFalse((destination/'user_config_override.h').exists())
            self.assertFalse((destination/'firmware.bin').exists())

    def test_recursive_or_incomplete_cache_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)
            with self.assertRaises(w.Rejected):prepare.seed_public_cache(source,source/'child')
            with self.assertRaises(w.Rejected):prepare.seed_public_cache(source,source.parent/'unused-destination')
