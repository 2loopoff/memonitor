#!/usr/bin/env python3
"""Fail closed on unexpected tracked files, runtime data and common secret patterns."""
import re
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PUBLIC_FILES={
    '.gitignore','.githooks/pre-commit','.githooks/pre-push',
    'README.md','LICENSE','manage.py','service.py','storage_app.py',
    'template.html',
    'test_memonitor.py',
    'scripts/check_release.py',
}
HISTORICAL_FILES={'changes.py','config.py','colors.json','welcome.html','PRIVACY.md','test_changes.py','test_service.py','test_storage_app.py','test_packaging.py'}
PATTERNS={
    'private key':r'-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY',
    'GitHub token':r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,})\b',
    'API token':r'\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}\b',
    'AWS access key':r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b',
    'Slack token':r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b',
    'bearer credential':r'(?i)\bBearer\s+[A-Za-z0-9_.=-]{20,}',
    'JWT':r'\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b',
    'personal absolute path':r'/(?:Users|home)/[A-Za-z0-9_.-]+',
    'credential in URL':r'https?://[^\s/<>]+:[^\s/<>]+@',
}

def findings(path, data, historical=False):
    errors=[]
    if path not in PUBLIC_FILES and not (historical and path in HISTORICAL_FILES):errors.append('file is not allowlisted')
    if len(data)>300_000:errors.append('unexpectedly large source file')
    try:text=data.decode('utf-8')
    except UnicodeDecodeError:return errors+['binary/non-UTF-8 file']
    for name,pattern in PATTERNS.items():
        if re.search(pattern,text):errors.append(name)
    # Real email addresses in source are not required by this project.
    for email in re.findall(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b',text):
        if not email.endswith('@users.noreply.github.com'):errors.append('non-noreply email')
    return sorted(set(errors))

def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT,stderr=subprocess.DEVNULL)

def check():
    failures=[];blobs={};checked=set()
    for raw in git('ls-files','--stage','-z').split(b'\0'):
        if not raw:continue
        header,path=raw.split(b'\t',1);mode,oid,stage=header.decode().split();path=path.decode()
        if stage!='0':failures.append((path,'unresolved index'))
        if mode not in ('100644','100755'):failures.append((path,'symlink or unsupported mode'))
        blobs[(path,oid)]=False
    commits=git('rev-list','--all').decode().splitlines()
    for commit in commits:
        for raw in git('ls-tree','-rz',commit).split(b'\0'):
            if not raw:continue
            header,path=raw.split(b'\t',1);mode,kind,oid=header.decode().split();path=path.decode()
            if mode not in ('100644','100755') or kind!='blob':failures.append((path,'non-regular file in history'))
            else:blobs.setdefault((path,oid),True)
        meta=git('show','-s','--format=%ae%x00%ce%x00%B',commit).decode().split('\0',2)
        for email in meta[:2]:
            if not re.fullmatch(r'[A-Za-z0-9+_.-]+@users\.noreply\.github\.com',email):
                failures.append(('commit '+commit[:12],'non-noreply author/committer email'))
        for issue in findings('README.md',meta[2].encode()):failures.append(('commit '+commit[:12],issue))
    for (path,oid) in blobs:
        for issue in findings(path,git('cat-file','blob',oid),historical=blobs[(path,oid)]):failures.append((path,issue))
        checked.add(path)
    if not checked:failures.append(('index','no files staged or committed'))
    if failures:
        for path,issue in sorted(set(failures)):print(f'BLOCKED: {path}: {issue}',file=sys.stderr)
        return 1
    print(f'PASS: {len(checked)} allowed paths, {len(blobs)} file versions, {len(commits)} commits. Review text changes before publishing.')
    return 0

if __name__=='__main__':
    try:raise SystemExit(check())
    except (subprocess.CalledProcessError,UnicodeError,ValueError) as error:
        print('BLOCKED: could not complete repository audit: '+type(error).__name__,file=sys.stderr)
        raise SystemExit(1)
