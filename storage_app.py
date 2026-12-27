#!/usr/bin/env python3
"""Local metadata audit and self-contained storage browser. No data deletion."""
import fcntl
import argparse, concurrent.futures, datetime as dt, hashlib, json, os, plistlib, stat, subprocess, sys, time
from pathlib import Path
APP=Path(__file__).resolve().parent
HOME = Path.home()
DATA_DIR = Path(os.environ.get('MEMONITOR_DATA_DIR', HOME / 'Library' / 'Application Support' / 'memonitor')).expanduser().resolve()

def ensure_runtime():
    os.umask(0o077)
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    (DATA_DIR / 'reports').mkdir(exist_ok=True, mode=0o700)

REPORTS=DATA_DIR/'reports'
SKIP={'CloudStorage','Mobile Documents','CloudDocs','Keychains','.ssh','.aws','Volumes'}
COLORS={'projects': '#306CE8', 'git': '#DE8C2D', 'caches': '#268F79', 'applications': '#8A64C9', 'videos': '#D56D7F', 'downloads': '#559AAD', 'codex': '#647FC5', 'other': '#8E98A7', 'free': '#E7E9ED'}
LIMIT=1_000_000
DETAIL_THRESHOLD=100_000_000
MAX_DEPTH=64

MIN_BYTES = 1_000_000
MAX_ROWS = 2000

def inventory(scans, bases=()):
    roots={}; entries={}
    for scan in scans:
        root=scan['path']; roots[root]={'complete':scan['status']=='measured', 'files_complete':not scan.get('tracking_limited',False), 'typed':'kinds' in scan, 'detail_threshold':scan.get('detail_threshold'), 'detail_depth':scan.get('detail_depth',5)}
        kinds=scan.get('kinds',{})
        for path,size in scan.get('groups',{}).items():
            if size>=MIN_BYTES:
                entries[path]={'bytes':size,'kind':kinds.get(path,'unknown'),'root':root}
        for path,record in scan.get('files',{}).items():
            entries[path]={**record,'kind':'file','root':root}
    return {'version':1,'roots':roots,'entries':entries,'bases':list(bases)}

def compare(before, after, before_time, after_time):
    result={'before':before_time,'after':after_time,'rows':[], 'unverified':0,'threshold':MIN_BYTES}
    if not before:
        result['baseline']=True;return result
    old=before['entries'];new=after['entries']; old_ids={v['identity'] for v in old.values() if v.get('identity')}
    for path,n in new.items():
        # Report material growth only; do not count parent and child sums together.
        if n['kind']=='unknown':continue
        prior=old.get(path);a=after['roots'][n['root']];b=before['roots'].get(n['root'])
        row={'path':path,'kind':n['kind'],'bytes':n['bytes'],'before':prior['bytes'] if prior else None,'delta':None}
        if prior:
            if n['bytes']-prior['bytes']<MIN_BYTES:continue
            comparable=(a['complete'] and b and b['complete'])
            if n['kind']=='file' and prior.get('kind')=='file':
                comparable=True  # Each file stat is complete even when the directory scan is partial.
            if prior.get('kind') not in ('unknown',n['kind']):comparable=False
            if n.get('identity') and prior.get('identity') and n['identity']!=prior['identity']:
                result['unverified']+=1;continue
            if not comparable:
                result['unverified']+=1;continue
            row.update(status='growth',delta=n['bytes']-prior['bytes'])
        else:
            if n.get('identity') in old_ids:continue  # Moved/renamed; not a newly observed allocation.
            covered=bool(b and b['complete'] and b['files_complete'])
            if covered and not b['typed'] and len(Path(path).relative_to(n['root']).parts)>5:covered=False
            if not b:covered=str(Path(n['root']).parent) in before.get('bases',[])
            if b and n['kind']=='directory':
                # Expanded coverage must not turn existing deep folders into new data.
                if len(Path(path).relative_to(n['root']).parts)>b.get('detail_depth',5):covered=False
                if b.get('detail_threshold') is not None and path!=n['root']:
                    parent=old.get(str(Path(path).parent))
                    if not parent or parent['bytes']<=b['detail_threshold']:covered=False
            if not covered or not a['complete']:
                result['unverified']+=1;continue
            row.update(status='first_seen',delta=None)
        result['rows'].append(row)
    result['rows'].sort(key=lambda r:r['delta'] if r['delta'] is not None else r['bytes'],reverse=True)
    result['total_rows']=len(result['rows']);result['rows']=result['rows'][:MAX_ROWS]
    return result


def local_now():
    return dt.datetime.now(dt.timezone.utc).astimezone()

def now(): return local_now().isoformat(timespec='seconds')

def snapshot_time(path):
    # File names use dashes in both the clock time and the UTC offset.
    stamp = path.stem
    return dt.datetime.strptime(stamp[:-3] + stamp[-2:], '%Y-%m-%dT%H-%M-%S%z')

def atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    tmp=path.with_suffix(path.suffix+'.new');tmp.write_text(value);tmp.replace(path)
def leaf(name,size,color='other',note='',path=None):
    return {'name':name,'bytes':size,'color':COLORS.get(color,color),'note':note,'path':path,'children':[]}
def directory(name,size,groups,prefix,color='other',note='',depth=0,_index=None):
    node=leaf(name,size,color,note,prefix)
    if size<=DETAIL_THRESHOLD or depth>=MAX_DEPTH:return node
    prefix=prefix.rstrip('/')
    if _index is None:
        index={}
        for k,v in groups.items():
            if '/' in k:index.setdefault(k.rsplit('/',1)[0],[]).append((k,v))
        _index=index
    children=list(_index.get(prefix,[]))
    children.sort(key=lambda kv:kv[1],reverse=True)
    kept=[(k,v) for k,v in children if v>=LIMIT][:60]
    for k,v in kept:node['children'].append(directory(k.rsplit('/',1)[-1],v,groups,k,color,depth=depth+1,_index=_index))
    missing=size-sum(v for k,v in kept)
    if kept and missing>LIMIT:node['children'].append(leaf('Other files',missing,color,'Small files and entries not listed separately.'))
    if sum(c['bytes'] for c in node['children'])>size+LIMIT:node['note']+=' Parent and child sizes differ due to scan timing or shared blocks.'
    return node

def finish(snapshot):
    def walk(n,key):
        n['id']=key
        for c in n['children']:
            token=hashlib.sha256((c.get('path') or c['name']).encode()).hexdigest()[:12]
            walk(c,key+'/'+token)
    snapshot['tree']['children'].sort(key=lambda x:x['bytes'],reverse=True)
    walk(snapshot['tree'],'disk')
    assert all(c['bytes']>=0 for c in snapshot['tree']['children'])
    assert abs(sum(c['bytes'] for c in snapshot['tree']['children'])-snapshot['physical'])<2
    return snapshot

def worker(path):
    started=time.monotonic();root=Path(path);device=root.lstat().st_dev
    seen=set();errors=excluded=count=0;limited=False;files={};tracking_limited=False
    if device != HOME.lstat().st_dev:
        return {'path':str(root),'bytes':None,'status':'excluded','excluded':1}

    def exhausted():
        nonlocal limited
        if time.monotonic()-started>90 or count>=700000:
            limited=True;return True
        return False

    def visit(folder,depth,s):
        nonlocal errors,excluded,count,limited,tracking_limited
        q=str(folder)
        if s.st_dev!=device or stat.S_ISLNK(s.st_mode) or folder.name in SKIP or getattr(s,'st_flags',0)&0x40000000:
            excluded+=1;return 0,{},{}
        ident=(s.st_dev,s.st_ino)
        if ident in seen:return 0,{},{}
        seen.add(ident)
        total=s.st_blocks*512
        if stat.S_ISREG(s.st_mode):
            if total>=LIMIT:
                if len(files)<20000:files[q]={'bytes':total,'identity':str(s.st_dev)+':'+str(s.st_ino)}
                else:tracking_limited=True
                return total,{q:total},{q:'file'}
            return total,{},{}
        if not stat.S_ISDIR(s.st_mode):return 0,{},{}
        groups={};kinds={}
        if depth>=MAX_DEPTH:
            limited=True
        else:
            try:
                with os.scandir(folder) as entries:
                    for e in entries:
                        if exhausted():break
                        try:
                            z=e.stat(follow_symlinks=False);count+=1
                            size,children,types=visit(Path(e.path),depth+1,z)
                            total+=size;groups.update(children);kinds.update(types)
                        except OSError:errors+=1
            except OSError:errors+=1
        # Metadata is needed to measure totals; retain detail only for large folders.
        if total<=DETAIL_THRESHOLD:groups={};kinds={}
        groups[q]=total;kinds[q]='directory'
        return total,groups,kinds

    size,groups,kinds=visit(root,0,root.lstat())
    groups.setdefault(str(root),size)
    return {'path':str(root),'bytes':size,'groups':groups,'kinds':kinds,'files':files,'tracking_limited':tracking_limited,'detail_threshold':DETAIL_THRESHOLD,'detail_depth':MAX_DEPTH,'errors':errors,'excluded':excluded,'limited':limited,'status':'partial' if errors or limited else 'measured'}

def disk():
    r=subprocess.run(['/usr/sbin/diskutil','apfs','list','-plist'],capture_output=True,check=True,timeout=12)
    containers=plistlib.loads(r.stdout)['Containers']
    c=next(c for c in containers if any('Data' in v.get('Roles',[]) and v.get('Name')=='Data' for v in c['Volumes']))
    r=subprocess.run(['/usr/sbin/diskutil','list','-plist','internal','physical'],capture_output=True,check=True,timeout=12)
    physical=plistlib.loads(r.stdout)['AllDisksAndPartitions']
    store=c['PhysicalStores'][0]['DeviceIdentifier']
    p=next(p for p in physical if any(x['DeviceIdentifier']==store for x in p.get('Partitions',[])))
    return c,p['Size']

def collect():
    started=now();before,physical=disk();targets=[];unavailable=[];bases=[]
    for base in [HOME,HOME/'Documents',HOME/'Library',Path('/System/Volumes/Data')]:
        try:
            entries=list(os.scandir(base));bases.append(str(base))
        except OSError:
            unavailable.append(str(base));continue
        for e in entries:
            if e.name in SKIP:continue
            if base==HOME and e.name in ('Documents','Library'):continue
            if str(base)=='/System/Volumes/Data' and e.name in ('Users','home'):continue
            if base==HOME/'Library' and e.name in ('Containers','Group Containers'):
                unavailable.append(e.path);continue
            targets.append(e.path)
    def run(p):
        try:
            r=subprocess.run([sys.executable,__file__,'--worker',p],capture_output=True,text=True,timeout=95)
            if r.returncode:return {'path':p,'bytes':None,'status':'unavailable'}
            return json.loads(r.stdout)
        except subprocess.TimeoutExpired:return {'path':p,'bytes':None,'status':'timeout'}
    scans=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for r in pool.map(run,targets):scans.append(r)
    after,physical=disk();data=next(v['CapacityInUse'] for v in after['Volumes'] if 'Data' in v.get('Roles',[]))
    known=sum(r['bytes'] or 0 for r in scans)
    if known>data:raise ValueError('Directory estimates exceed Data volume allocation; preserve last valid page')
    nodes=[]
    def grouped(name,selected,color='other'):
        size=sum(r['bytes'] or 0 for r in selected);n=leaf(name,size,color)
        for r in selected:
            if r['bytes'] is None:continue
            note='Lower bound: access errors or scan limits.' if r['status']!='measured' else ''
            if r['bytes']>=LIMIT:n['children'].append(directory(Path(r['path']).name,r['bytes'],r['groups'],r['path'],color,note))
        rem=size-sum(c['bytes'] for c in n['children'])
        if rem>LIMIT:n['children'].append(leaf('Other files',rem,color))
        if any(r['status']!='measured' for r in selected):n['note']='Some directories are unavailable or partially scanned. Unmeasured space is included in the disk remainder.'
        return n
    doc=[r for r in scans if str(Path(r['path']).parent)==str(HOME/'Documents')];lib=[r for r in scans if str(Path(r['path']).parent)==str(HOME/'Library')]
    nodes.append(grouped('Projects and documents',doc,'projects'));ln=grouped('Application data and caches',lib,'applications');ln['note']+=' Containers and Group Containers are excluded; their sizes are unverified.';nodes.append(ln)
    singles={'.codex':('Codex','codex'),'.cache':('.cache caches','caches'),'miniconda3':('Miniconda','other'),'Downloads':('Downloads','downloads')}
    for key,(name,col) in singles.items():
        r=next((r for r in scans if r['path']==str(HOME/key)), {'bytes':None})
        if r['bytes'] is not None:nodes.append(directory(name,r['bytes'],r['groups'],r['path'],col,'Lower bound.' if r['status']!='measured' else ''))
    other=[r for r in scans if str(Path(r['path']).parent)==str(HOME) and Path(r['path']).name not in singles];nodes.append(grouped('Other user files',other))
    app=next((r for r in scans if r['path']=='/System/Volumes/Data/Applications'), {'bytes':None})
    if app['bytes'] is not None:nodes.append(directory('Installed applications',app['bytes'],app['groups'],app['path'],'applications','Measured portion of /Applications.'))
    sy=[r for r in scans if str(Path(r['path']).parent)=='/System/Volumes/Data' and r!=app];nodes.append(grouped('System directories and tools',sy))
    nodes.append(leaf('Unallocated',data-known,note='Calculated remainder: inaccessible or excluded areas, shared APFS blocks, and changes during the scan. Not a list of removable files.'))
    sy=leaf('macOS, system volumes and APFS',after['CapacityCeiling']-after['CapacityFree']-data)
    sy['children']=[leaf(v['Name'],v['CapacityInUse']) for v in after['Volumes'] if 'Data' not in v.get('Roles',[])]
    rem=sy['bytes']-sum(n['bytes'] for n in sy['children'])
    if rem>0:sy['children'].append(leaf('APFS metadata',rem))
    nodes.extend([sy,leaf('Separate system partitions',physical-after['CapacityCeiling'],note='Boot, recovery, and reserved partition space.'),leaf('Free space',after['CapacityFree'],'free','Free space in the shared APFS container.')])
    root=leaf('Entire disk',physical);root['children']=nodes
    snapshot=finish({'time':now(),'started':started,'physical':physical,'free':after['CapacityFree'],'freeBefore':before['CapacityFree'],'tree':root,'status':'partial','limitations':'Folder sizes estimate allocated blocks. APFS clones and hard links across separate scans can affect totals. Cloud storage, other devices, sensitive directories, and symlinks are excluded. Containers and Group Containers are not scanned.','source':'Fresh bounded metadata scan'})
    snapshot['warnings']=[{'path':r['path'],'status':r['status'],'errors':r.get('errors',0),'limited':r.get('limited',False)} for r in scans if r['status']!='measured'] + [{'path':p,'status':'excluded'} for p in unavailable]
    snapshot['inventory']=inventory(scans,bases)
    previous=json.loads((DATA_DIR/'latest.json').read_text()) if (DATA_DIR/'latest.json').exists() else None
    old=previous.get('inventory') if previous else None
    if previous and old is None:
        report=REPORTS/('app-audit-'+previous['time'].replace(':','-')+'.json')
        if report.exists():old=inventory(json.loads(report.read_text())['scans'])
    snapshot['changes']=compare(old,snapshot['inventory'],previous['time'] if previous else None,snapshot['time'])
    stamp=snapshot['time'].replace(':','-');atomic(REPORTS/f'app-audit-{stamp}.json',json.dumps({'snapshot':snapshot,'scans':scans,'excluded':unavailable},ensure_ascii=False))
    return snapshot

def render(snapshot):
    history=DATA_DIR/'snapshots';history.mkdir(exist_ok=True)
    target=history/(snapshot['time'].replace(':','-')+'.json');atomic(target,json.dumps(snapshot,ensure_ascii=False))
    recent=sorted(history.glob('*.json'),key=snapshot_time)[-30:];snaps=[finish(json.loads(p.read_text())) for p in recent]
    payload=json.dumps({'snapshots':[{k:v for k,v in snap.items() if k!='inventory'} for snap in snaps]},ensure_ascii=False).replace('</','<\\/')
    html=(APP/'template.html').read_text().replace('__STORAGE_DATA__',payload)
    atomic(DATA_DIR/'index.html',html);atomic(DATA_DIR/'latest.json',json.dumps(snapshot,ensure_ascii=False,indent=2))
    print(json.dumps({'time':snapshot['time'],'page':str(DATA_DIR/'index.html'),'freeGB':snapshot['free']/1e9,'categories':len(snapshot['tree']['children']),'status':snapshot['status']},ensure_ascii=False))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--worker');parser.add_argument('--refresh',action='store_true');parser.add_argument('--render',action='store_true');args=parser.parse_args()
    if args.worker:print(json.dumps(worker(args.worker)));return
    ensure_runtime()
    if args.refresh:
        try:
            with (DATA_DIR/'refresh.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
                render(collect())
        except Exception as e:
            atomic(DATA_DIR/'last-error.json',json.dumps({'time':now(),'error':str(e)},ensure_ascii=False));print('Refresh failed; previous page preserved:',str(e),file=sys.stderr);sys.exit(1)
    elif args.render:render(json.loads((DATA_DIR/'latest.json').read_text()))
    else:parser.error('Choose --refresh or --render')
if __name__=='__main__':main()
