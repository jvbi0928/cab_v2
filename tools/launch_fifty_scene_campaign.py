"""Launch a durable batch with explicit, credential-free proxy propagation.

systemd --user does not inherit a calling terminal's proxy variables. Never
copy the whole environment, credentials, authentication files or API keys.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]


def proxy_arguments(environment):
    args=[]
    for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY'):
        upper=environment.get(key);lower=environment.get(key.lower())
        if upper and lower and upper!=lower:raise ValueError('conflicting upper/lower proxy settings: '+key)
        value=upper or lower
        if not value:continue
        if any(c in value for c in ('\n','\r','\x00')):raise ValueError('invalid proxy environment value')
        if key!='NO_PROXY':
            parsed=urlsplit(value)
            if parsed.scheme not in ('http','https','socks5','socks5h') or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError('explicit supported proxy without credentials required')
        args.extend(['--setenv='+key+'='+value,'--setenv='+key.lower()+'='+value])
    return args


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path)
    p.add_argument('--unit',required=True);p.add_argument('--prior-campaign',type=Path)
    a=p.parse_args()
    if not re.match(r'^cba-fifty-[a-z0-9-]+$',a.unit):raise ValueError('scoped experiment unit name required')
    if a.root.exists() or a.root!=a.root.resolve() or not a.root.parent.is_dir():raise ValueError('fresh canonical output root required')
    command=['systemd-run','--user','--unit='+a.unit,'--working-directory='+str(ROOT),'--property=RuntimeMaxSec=86400']
    proxies=proxy_arguments(os.environ);command+=proxies
    command+=['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/run_fifty_scene_campaign.py'),'all','--root',str(a.root)]
    if a.prior_campaign:command+=['--prior-campaign',str(a.prior_campaign)]
    print('Forwarded proxy variable names: '+', '.join(arg.split('=',2)[1] for arg in proxies),flush=True)
    subprocess.check_call(command,cwd=str(ROOT))


if __name__=='__main__':main()
