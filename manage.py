#!/usr/bin/env python3
"""Install or stop the current user's local service; never changes audit data."""
import argparse
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
from storage_app import DATA_DIR, ensure_runtime

APP=Path(__file__).resolve().parent
LABEL='local.memonitor'

def configuration(app=APP, python=None, data=DATA_DIR):
    return {'Label':LABEL,'ProgramArguments':[python or sys.executable,str(app/'service.py')],
            'WorkingDirectory':str(app),'RunAtLoad':True,'KeepAlive':True,'ThrottleInterval':30,
            'ProcessType':'Background','LowPriorityIO':True,'Nice':10,
            'EnvironmentVariables':{'PYTHONUNBUFFERED':'1','PYTHONDONTWRITEBYTECODE':'1','MEMONITOR_DATA_DIR':str(data)},
            'StandardOutPath':str(data/'service.log'),'StandardErrorPath':str(data/'service-error.log')}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['install','start','stop','uninstall'])
    args=parser.parse_args()
    if sys.platform!='darwin':parser.error('Autostart requires macOS')
    if sys.version_info<(3,11):parser.error('Python 3.11 or newer is required')
    target=Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')
    domain=f'gui/{os.getuid()}'
    if args.action=='install':
        if target.exists():parser.error('Already installed; use start or uninstall before reinstalling')
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(('127.0.0.1',8767))==0:parser.error('Port 8767 is in use; stop the existing service first')
        ensure_runtime();target.parent.mkdir(exist_ok=True)
        with target.open('xb') as f:plistlib.dump(configuration(),f)
        target.chmod(0o644)
    if args.action in ('install','start'):
        subprocess.run(['/bin/launchctl','bootstrap',domain,str(target)],check=True,timeout=20)
        print('http://127.0.0.1:8767/')
    else:
        result=subprocess.run(['/bin/launchctl','bootout',domain+'/'+LABEL],capture_output=True,text=True,timeout=20)
        if result.returncode and 'No such process' not in result.stderr:
            raise SystemExit(result.stderr.strip() or 'Could not stop service')
        if args.action=='uninstall':target.unlink(missing_ok=True)
        print('Service stopped; audit data preserved')
if __name__=='__main__':main()
