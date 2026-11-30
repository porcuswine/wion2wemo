"""Temporary reply rule scoping and native Windows round-trip."""
import json
import os
import unittest
from unittest.mock import patch,Mock
from windows_firewall import SetupFirewall


class TestFirewall(unittest.TestCase):
    def test_rule_scope_and_no_password_arguments(self):
        firewall=SetupFirewall()
        with patch('windows_firewall.subprocess.run',return_value=Mock(returncode=0)) as run:
            firewall.open();firewall.close()
        self.assertFalse(firewall.active)
        script=run.call_args_list[0].args[0][-1]
        for item in ["LocalSubnet","Wireless","8900,49194","$rule.ApplicationName=$p.exe"]:self.assertIn(item,script)
        self.assertEqual([json.loads(c.kwargs['input'])['action'] for c in run.call_args_list],['add','remove'])
        self.assertNotIn('password',script.lower())

    @unittest.skipUnless(os.name=='nt','Windows Firewall COM')
    def test_native_rule_add_remove(self):
        firewall=SetupFirewall()
        try:firewall.open();self.assertTrue(firewall.active)
        finally:firewall.close()
