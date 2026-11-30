"""Experimental Wi-Fi restore client for the device-bound restorer, not Tasmota."""
import argparse
import datetime
import json
from pathlib import Path
import secrets
import time
import urllib.request
import recovery
import wion_flash as w
from private_files import check_private, private_directory


class Restorer:
    def __init__(self,profile):
        self.profile=profile
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(self,path,data=None,headers=None,timeout=15):
        req=urllib.request.Request('http://'+self.profile['host']+path,data=data,
            headers={'X-Restore-Key':self.profile['key'],**(headers or {})})
        with self.opener.open(req,timeout=timeout) as response:return response.read(w.FLASH+8192)
    def info(self):
        info=json.loads(self.request('/info'))
        w.require(info.get('restorer')=='wion-stock-restore-v1' and info.get('bounds_ok') is True and
                  w.mac(info['station_mac'])==self.profile['mac'],'Restorer identity/layout mismatch')
        return info


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',required=True)
    parser.add_argument('--candidate',required=True)
    parser.add_argument('--backup',required=True)
    parser.add_argument('--second-backup',required=True)
    parser.add_argument('--write',action='store_true')
    parser.add_argument('--outlets-empty',action='store_true')
    parser.add_argument('--commit',action='store_true',help='Commit only a previously verified staged restore')
    args=parser.parse_args(argv)
    path=Path(args.profile).expanduser().resolve()
    w.require(check_private(path),'Restorer profile must be private')
    profile=json.loads(path.read_text());profile['mac']=w.mac(profile['mac'])
    w.require(w.re.fullmatch(r'[A-Za-z0-9.-]+',profile['host']) is not None,'Use an IP/hostname')
    candidate=Path(args.candidate).read_bytes();sha=w.digest(candidate)
    w.require(sha==profile['candidate_sha256'],'Wrong device-bound candidate')
    report=recovery.analyze(candidate,sha)
    w.require(report['selected_bank']==2,'Candidate must select stock bank2')
    first,second=[Path(p).expanduser().resolve() for p in (args.backup,args.second_backup)]
    w.require(first!=second,'Two distinct backup paths required')
    if not args.write:
        print('DRY RUN: candidate checks passed. No network or device writes.');return 0
    w.require(args.outlets_empty,'Confirm every outlet is empty')
    events=[];journal_path=path.parent/('restore-journal-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)+'.json')
    def journal(phase,**values):
        events.append({'time':datetime.datetime.now(datetime.timezone.utc).isoformat(),'phase':phase,**values})
        w.private_json(journal_path,events);print(phase,flush=True)
    restorer=Restorer(profile);info=restorer.info()
    if args.commit:
        w.require(info.get('staged') is True and info.get('received')==w.FLASH,'No complete verified staged candidate')
        w.require(first.is_file() and second.is_file() and check_private(first) and check_private(second),'Existing private backups required')
        a,b=first.read_bytes(),second.read_bytes()
        w.require(len(a)==w.FLASH and a==b and w.digest(a)==info['backup_sha256'],'Backup/device hash mismatch')
        journal('restore_commit_requested',candidate_sha256=sha,backup_sha256=w.digest(a))
        reply=restorer.request('/commit',data=b'',headers={'X-Backup-SHA256':w.digest(a)})
        w.require(reply==b'stock restore armed; verify factory firmware after reboot','Commit response ambiguous; inspect actual device')
        journal('restore_armed')
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            try:
                _,_,stock=w.discover(profile['host'],timeout=3)
                w.require(stock['firmware']=='1.6.3' and stock['identity']=='ECO-'+profile['mac'].replace(':','')[-8:].upper(),'Unexpected stock identity/version')
                journal('stock_firmware_verified',**stock);return 0
            except (OSError,w.Rejected):time.sleep(2)
        print('Restore armed; no stock station response yet. Check factory hotspot/physical indicator. Never replay writes blindly.')
        return 2
    w.require(not info.get('staged') and info.get('received')==0,'Already staged/partial: inspect; no automatic replay')
    w.require(not first.exists() and not second.exists(),'Use new backup paths')
    private_directory(first.parent);private_directory(second.parent)
    data=restorer.request('/backup',timeout=90);info=restorer.info()
    w.require(info['backup_complete'] and w.digest(data)==info['backup_sha256'],'Restorer/device backup mismatch')
    backup_sha=w.save_backups(data,first,second)
    journal('restorer_backup_verified',bytes=len(data),sha256=backup_sha,qualification='After restorer installation; not a pre-restorer dump')
    boundary='Restore-'+secrets.token_hex(16)
    body=('--'+boundary+'\r\nContent-Disposition: form-data; name="firmware"; filename="candidate.bin"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()+candidate+('\r\n--'+boundary+'--\r\n').encode()
    result=restorer.request('/stage',data=body,headers={'Content-Type':'multipart/form-data; boundary='+boundary,'X-Candidate-SHA256':sha},timeout=120)
    w.require(result==b'stock payload staged and verified','Stage rejected')
    info=restorer.info();w.require(info['staged'] and info['received']==w.FLASH,'Staged readback mismatch')
    journal('stock_payload_staged',candidate_sha256=sha)
    print('Stock payload verified. Boot and SDK tail not committed. Copy backups independently, then explicitly commit.')
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except (w.Rejected,OSError,ValueError,KeyError) as error:
        print('STOP: '+(str(error) if isinstance(error,w.Rejected) else type(error).__name__)+'; no automatic retry.')
        raise SystemExit(1)
