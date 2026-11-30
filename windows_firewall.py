"""Temporary app-only, local-subnet UDP reply rule; never changes default firewall policy."""
import json
import os
import subprocess
import sys
import uuid
from private_files import hidden_process
import wion_flash as w


class SetupFirewall:
    def __init__(self):
        self.name='wion2wemo-setup-'+uuid.uuid4().hex;self.active=False

    def run(self,action):
        data={'action':action,'name':self.name,'exe':os.path.abspath(sys.executable)}
        script=r"""$ErrorActionPreference='Stop';$p=[Console]::In.ReadToEnd()|ConvertFrom-Json;
$policy=New-Object -ComObject HNetCfg.FwPolicy2;
if($p.action -eq 'add'){
 foreach($old in @($policy.Rules)){if($old.Grouping -eq 'WiOn2WeMo temporary setup' -and $old.ApplicationName -eq $p.exe -and $old.Name -match '^wion2wemo-setup-[0-9a-f]{32}$'){$policy.Rules.Remove($old.Name)}};
 $rule=New-Object -ComObject HNetCfg.FWRule;$rule.Name=$p.name;$rule.Grouping='WiOn2WeMo temporary setup';
 $rule.ApplicationName=$p.exe;$rule.Protocol=17;$rule.LocalPorts='8900,49194';
 $rule.RemoteAddresses='LocalSubnet';$rule.InterfaceTypes='Wireless';$rule.Profiles=2147483647;
 $rule.Direction=1;$rule.Action=1;$rule.EdgeTraversal=$false;$rule.Enabled=$true;$policy.Rules.Add($rule);
}else{$policy.Rules.Remove($p.name)}"""
        environment=dict(os.environ);environment.pop('PSModulePath',None)
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
            input=json.dumps(data),capture_output=True,text=True,env=environment,**hidden_process())
        w.require(result.returncode==0,'Windows could not '+action+' the temporary app-only setup reply rule. Run the packaged app with its administrator prompt.')

    def open(self):self.run('add');self.active=True
    def close(self):
        if self.active:self.run('remove');self.active=False
