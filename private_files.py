"""Private-file checks for POSIX modes and native Windows ACLs."""
import csv
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess


def hidden_process():
    return {'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0)} if os.name=='nt' else {}


def windows_sid():
    result = subprocess.run(['whoami.exe', '/user', '/fo', 'csv', '/nh'],
                            capture_output=True, text=True, check=True, **hidden_process())
    rows = list(csv.reader(io.StringIO(result.stdout)))
    sid = rows[0][-1] if len(rows) == 1 else ''
    if not re.fullmatch(r'S-1-[0-9]+(?:-[0-9]+)+', sid):
        raise OSError('Cannot establish current Windows identity')
    return sid


def windows_acl(path):
    path = Path(path)
    script = r"""$ErrorActionPreference='Stop';
$p=[Console]::In.ReadToEnd()|ConvertFrom-Json;
$a=if([System.IO.Directory]::Exists($p.path)){[System.IO.Directory]::GetAccessControl($p.path)}else{[System.IO.File]::GetAccessControl($p.path)};
$o=$a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;
$r=@($a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])|Where-Object {$_.AccessControlType -eq 'Allow'}|ForEach-Object {$_.IdentityReference.Value});
@{owner=$o;allow=$r}|ConvertTo-Json -Compress"""
    environment = dict(os.environ)
    environment.pop('PSModulePath', None)
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                            input=json.dumps({'path':str(path.resolve())}), capture_output=True, text=True, env=environment, **hidden_process())
    if result.returncode:
        raise OSError('Windows ACL inspection failed: '+result.stderr.strip())
    return json.loads(result.stdout)


def check_private(path):
    path = Path(path)
    if os.name != 'nt':
        return path.exists() and stat.S_IMODE(path.stat().st_mode) & 0o077 == 0
    acl = windows_acl(path)
    sid = windows_sid()
    # OWNER RIGHTS grants permissions only to the separately validated owner.
    allowed = {sid, 'S-1-5-18', 'S-1-5-32-544', 'S-1-3-4'}
    return acl['owner'] in {sid, 'S-1-5-32-544'} and set(acl['allow']) <= allowed


def private_directory(path):
    path = Path(path)
    existed=path.exists()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == 'nt':
        if existed:
            if not check_private(path):raise OSError('Choose a new private folder; existing directory permissions were not changed')
            return path
        sid = windows_sid()
        subprocess.run(['icacls.exe', str(path.resolve()), '/inheritance:r',
                        '/grant:r', '*'+sid+':(OI)(CI)F'],
                       capture_output=True, check=True, **hidden_process())
        if not check_private(path):
            raise OSError('Directory has additional Windows access rules: '+json.dumps(windows_acl(path))+'; current SID '+sid)
    elif not check_private(path):
        raise OSError('Choose a private directory (POSIX mode 700)')
    return path
