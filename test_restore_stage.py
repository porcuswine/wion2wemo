"""Experimental restore-client gates with synthetic images and mocked transport."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock
import test_recovery as fixtures
import recovery
import restore_stage as stage
import wion_flash as w


class TestRestoreClient(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.TestRecovery();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        image,_=recovery.candidate(self.fixture.data,w.digest(self.fixture.data))
        self.image=self.root/'candidate.bin';self.image.write_bytes(image)
        self.profile=self.root/'restore-profile-private.json'
        w.private_json(self.profile,{'mac':'38:2b:78:00:00:01','host':'192.0.2.20','key':'test-key',
                                     'candidate_sha256':w.digest(image)})
        self.args=['--profile',str(self.profile),'--candidate',str(self.image),'--backup',str(self.root/'a.bin'),
                   '--second-backup',str(self.root/'b.bin')]

    def test_dry_run_never_opens_transport(self):
        with patch.object(stage,'Restorer') as client,contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stage.main(self.args),0);client.assert_not_called()

    def test_empty_outlet_confirmation_precedes_transport(self):
        with patch.object(stage,'Restorer') as client:
            with self.assertRaises(w.Rejected):stage.main(self.args+['--write'])
            client.assert_not_called()

    def test_commit_requires_matching_existing_backups_before_post(self):
        client=Mock();client.info.return_value={'staged':True,'received':w.FLASH,'backup_sha256':'not-matching'}
        w.save_backups(bytes(w.FLASH),self.root/'a.bin',self.root/'b.bin')
        with patch.object(stage,'Restorer',return_value=client):
            with self.assertRaises(w.Rejected):stage.main(self.args+['--write','--outlets-empty','--commit'])
            client.request.assert_not_called()
