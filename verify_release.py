"""Offline release smoke check; never discovers, controls or flashes a device."""
from pathlib import Path
import tempfile
import prebuilt
import wion_flash as w


def verify(folder=None):
    with tempfile.TemporaryDirectory() as root:
        request={'model':'SP-048W','mac':'38:2b:78:00:00:01','stock_mac':'3a:2b:78:00:00:01',
                 'stock_identity':'ECO-78000001','stock_host':'192.168.4.1','ssid':'Release Test','password':'synthetic-test-password','plug_name':'Patio Lights'}
        result=prebuilt.create_kit(request,Path(root)/'kit',folder=folder)
        _,profile,images=w.load_package(Path(root)/'kit')
        assert profile['hostname']=='patio-lights-000001' and profile['prebuilt']
        assert all(prebuilt.MAGIC in data for data in images.values())
        print('Offline bundled-firmware preparation passed; seconds:',result['seconds'])

if __name__=='__main__':verify()
