"""Name handling across native Windows and Linux build boundaries."""
import unittest
from unittest.mock import patch
import plug_name
import auto_setup
import wion_flash as w


class TestNames(unittest.TestCase):
    def test_friendly_name_preserved_and_hostname_safe_unique(self):
        friendly,host=plug_name.names('  Patio Lights  ','38:2b:78:00:00:01')
        self.assertEqual((friendly,host),('Patio Lights','patio-lights-000001'))
        self.assertNotEqual(host,plug_name.names(friendly,'38:2b:78:00:00:02')[1])
        self.assertEqual(plug_name.names("Café & Dad's Plug",'38:2b:78:00:00:01')[1],'cafe-dad-s-plug-000001')
        self.assertLessEqual(len(plug_name.names('A'*31,'38:2b:78:00:00:01')[1]),31)

    def test_blank_control_and_utf8_overflow_rejected(self):
        for value in ['','  ','Lamp\nBad','Lamp\x00Bad','Lamp\u202eBad','é'*16,'x'*32]:
            with self.subTest(value=value),self.assertRaises(w.Rejected):plug_name.names(value,'38:2b:78:00:00:01')
        self.assertEqual(plug_name.names('é'*15,'38:2b:78:00:00:01')[0],'é'*15)

    def test_legacy_default_and_non_latin_hostname_fallback(self):
        self.assertEqual(plug_name.names(None,'38:2b:78:00:00:01'),('WiOn WeMo Plug','wion-000001'))
        self.assertEqual(plug_name.names('灯','38:2b:78:00:00:01')[1],'wion-000001')


class TestNameWorkflow(unittest.TestCase):
    def test_automatic_invalid_name_stops_before_runtime_or_radio(self):
        workflow=auto_setup.AutomaticSetup({'station_mac':'38:2b:78:00:00:01'},preflight=lambda:self.fail('runtime called'))
        with self.assertRaises(w.Rejected):workflow.run('RC-031W','test','example-pass','example-pass','kit','backup',True,plug_name=' ')

    def test_gui_passes_name_to_build_worker(self):
        import tempfile
        from pathlib import Path
        from gui_backend import Session
        with tempfile.TemporaryDirectory() as folder:
            session=Session();session.phase='identified';session.model='RC-031W';session.stock_host='192.168.4.1'
            session.identity={'identity':'ECO-78000001','mac':'3a:2b:78:00:00:01'}
            with patch('gui_backend.prebuilt.create_kit') as build,patch.object(session,'load'):
                session.build(Path(folder)/'new','38:2b:78:00:00:01','test','example-pass','example-pass',plug_name='Patio Lights')
            self.assertEqual(build.call_args.args[0]['plug_name'],'Patio Lights')
