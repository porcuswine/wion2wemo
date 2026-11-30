"""Offline orchestration checks; no build or device write is performed."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wizard
import wion_flash as w


class TestWizard(unittest.TestCase):
    def session(self, fail=None, options=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        kit = Path(temporary.name)/'kit'
        answers = iter(['RC-031W', '', '', '', str(kit), '', '', 'yes', '', '', '192.0.2.20', 'yes'])
        calls = []
        def run(args):
            calls.append(args)
            if args[0] == fail or (fail == 'loader' and '--loader-only' in args):
                raise w.Rejected('test stop')
            if args[0] == 'prepare':
                kit.mkdir(mode=0o700)
                w.private_json(kit/'profile-private.json', {'target_host':'pending.invalid'})
        info = {'firmware':'1.6.3','identity':'ECO-78000001','mac':'3a:2b:78:00:00:01',
                'station_mac_candidate':'38:2b:78:00:00:01'}
        with patch('builtins.input', side_effect=lambda prompt:next(answers)), \
             patch.object(wizard.w,'discover',return_value=('192.168.4.1',b'',info)), \
             patch.object(wizard,'run',side_effect=run), contextlib.redirect_stdout(io.StringIO()):
            if fail:
                with self.assertRaises(w.Rejected):wizard.main(options or [])
            else:
                self.assertEqual(wizard.main(options or []),0)
                self.assertEqual(json.loads((kit/'profile-private.json').read_text())['target_host'],'192.0.2.20')
        return calls

    def test_build_validate_dry_run_loader_then_resume(self):
        calls = self.session()
        self.assertEqual([c[0] for c in calls], ['prepare','check','convert','convert','resume'])
        self.assertNotIn('--write', calls[2])
        self.assertIn('--loader-only', calls[3])
        self.assertIn('--write', calls[4])
        self.assertIn('--stock-mac', calls[0])

    def test_build_failure_never_flashes(self):
        self.assertEqual([c[0] for c in self.session('prepare')], ['prepare'])

    def test_loader_failure_never_resumes(self):
        self.assertEqual([c[0] for c in self.session('loader')], ['prepare','check','convert','convert'])

    def test_dry_run_failure_never_writes(self):
        self.assertEqual([c[0] for c in self.session('convert')], ['prepare','check','convert'])

    def test_declining_model_exception_never_discovers(self):
        with patch('builtins.input',side_effect=['SP-048W','no']), \
             patch.object(wizard.w,'discover') as discover, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(w.Rejected):wizard.main([])
            discover.assert_not_called()

    def test_cli_dispatch(self):
        with patch.object(wizard,'main',return_value=0) as setup:
            self.assertEqual(w.main(['setup']),0)
            setup.assert_called_once_with([])

    def test_supported_caches_are_forwarded_to_the_real_builder(self):
        calls=self.session(options=['--cache','/public-esphome','--tasmota-cache','/public-pio'])
        self.assertIn('--cache',calls[0]);self.assertIn('/public-esphome',calls[0])
        self.assertIn('--tasmota-cache',calls[0]);self.assertIn('/public-pio',calls[0])
