"""Native Windows privacy checks; synthetic ACL checks run on every platform."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import private_files as p


class TestPrivacy(unittest.TestCase):
    def test_owner_rights_rule_is_limited_to_validated_owner(self):
        path=Path('.')
        with patch.object(p.os,'name','nt'),patch.object(p,'Path',return_value=path), \
             patch.object(p,'windows_sid',return_value='S-1-5-21-1'), \
             patch.object(p,'windows_acl',return_value={'owner':'S-1-5-21-1','allow':['S-1-3-4','S-1-5-21-1']}):
            self.assertTrue(p.check_private(path))
        with patch.object(p.os,'name','nt'),patch.object(p,'Path',return_value=path), \
             patch.object(p,'windows_sid',return_value='S-1-5-21-1'), \
             patch.object(p,'windows_acl',return_value={'owner':'S-1-5-21-2','allow':['S-1-3-4']}):
            self.assertFalse(p.check_private(path))

    @unittest.skipUnless(os.name=='nt','Native Windows ACL operation')
    def test_everyone_read_rule_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            directory=p.private_directory(Path(folder)/'private')
            f=directory/'example.txt';f.write_text('synthetic')
            self.assertTrue(p.check_private(f))
            subprocess.run(['icacls.exe',str(f),'/grant','*S-1-1-0:R'],capture_output=True,check=True)
            self.assertFalse(p.check_private(f))

    def test_existing_directory_permissions_are_not_rewritten(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            directory=Path(folder)
            with patch.object(p.os,'name','nt'),patch.object(p,'Path',return_value=directory), \
                 patch.object(p,'check_private',return_value=False),patch.object(p.subprocess,'run') as run:
                with self.assertRaises(OSError):p.private_directory(directory)
                run.assert_not_called()
