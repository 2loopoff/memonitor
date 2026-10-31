#!/usr/bin/env python3
"""Local metadata audit and self-contained storage browser. No data deletion."""
from changes import inventory, compare
from config import DATA_DIR, HOME, TZ, ensure_runtime
import fcntl
import argparse, concurrent.futures, datetime as dt, hashlib, json, os, plistlib, stat, subprocess, sys, time
from pathlib import Path
from zoneinfo import ZoneInfo
APP=Path(__file__).resolve().parent
REPORTS=DATA_DIR/'reports'
SKIP={'CloudStorage','Mobile Documents','CloudDocs','Keychains','.ssh','.aws','Volumes'}
COLORS=json.loads((APP/'colors.json').read_text())
LIMIT=1_000_000

def now(): return dt.datetime.now(TZ).isoformat(timespec='seconds')
def atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    tmp=path.with_suffix(path.suffix+'.new');tmp.write_text(value);tmp.replace(path)
def leaf(name,size,color='other',note='',path=None):
    return {'name':name,'bytes':size,'color':COLORS.get(color,color),'note':note,'path':path,'children':[]}
def directory(name,size,groups,prefix,color='other',note='',depth=0,_index=None):
    node=leaf(name,size,color,note,prefix)
    if depth>=5:return node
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
    if kept and missing>LIMIT:node['children'].append(leaf('Другие файлы',missing,color,'Мелкие файлы и часть, не выделенная отдельными строками.'))
    if sum(c['bytes'] for c in node['children'])>size+LIMIT:node['note']+=' Размеры родителя и подпапок различаются из-за времени замера или общих блоков.'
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
    started=time.monotonic();root=Path(path);device=root.lstat().st_dev;groups={str(root):0};seen=set();stack=[(root,0)];errors=excluded=count=0;limited=False;kinds={};files={};tracking_limited=False
    if device != HOME.lstat().st_dev:
        return {'path':str(root),'bytes':None,'status':'excluded','excluded':1}
    while stack:
        if time.monotonic()-started>90 or count>700000:limited=True;break
        folder,depth=stack.pop()
        try:
            s=folder.lstat()
            if s.st_dev!=device or stat.S_ISLNK(s.st_mode) or folder.name in SKIP or getattr(s,'st_flags',0)&0x40000000:excluded+=1;continue
            items=[(str(folder),s)]
            if stat.S_ISDIR(s.st_mode):
                with os.scandir(folder) as entries:
                    for e in entries:
                        if time.monotonic()-started>90:limited=True;break
                        try:
                            z=e.stat(follow_symlinks=False);count+=1
                            if z.st_dev!=device or stat.S_ISLNK(z.st_mode) or e.name in SKIP or getattr(z,'st_flags',0)&0x40000000:excluded+=1;continue
                            if stat.S_ISDIR(z.st_mode):
                                if depth<25:stack.append((Path(e.path),depth+1))
                                else:limited=True
                            elif stat.S_ISREG(z.st_mode):items.append((e.path,z))
                        except OSError:errors+=1
            for q,z in items:
                ident=(z.st_dev,z.st_ino)
                if ident in seen:continue
                seen.add(ident);b=z.st_blocks*512
                kind='directory' if stat.S_ISDIR(z.st_mode) else 'file'
                if kind=='file' and b>=LIMIT:
                    if len(files)<20000:files[q]={'bytes':b,'identity':str(z.st_dev)+':'+str(z.st_ino)}
                    else:tracking_limited=True
                rel=os.path.relpath(q,root);parts=[] if rel=='.' else rel.split('/')
                for n in range(min(len(parts),5)+1):
                    k=str(root)+('/'+'/'.join(parts[:n]) if n else '');groups[k]=groups.get(k,0)+b
                    kinds[k]=kind if n==len(parts) else 'directory'
        except OSError:errors+=1
    return {'path':str(root),'bytes':groups[str(root)],'groups':groups,'kinds':kinds,'files':files,'tracking_limited':tracking_limited,'errors':errors,'excluded':excluded,'limited':limited,'status':'partial' if errors or limited else 'measured'}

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
            note='Нижняя оценка: ошибки доступа или лимит обхода.' if r['status']!='measured' else ''
            if r['bytes']>=LIMIT:n['children'].append(directory(Path(r['path']).name,r['bytes'],r['groups'],r['path'],color,note))
        rem=size-sum(c['bytes'] for c in n['children'])
        if rem>LIMIT:n['children'].append(leaf('Другие файлы',rem,color))
        if any(r['status']!='measured' for r in selected):n['note']='Часть каталогов недоступна или проверена не полностью. Неизмеренный объём входит в общий остаток диска.'
        return n
    doc=[r for r in scans if str(Path(r['path']).parent)==str(HOME/'Documents')];lib=[r for r in scans if str(Path(r['path']).parent)==str(HOME/'Library')]
    nodes.append(grouped('Проекты и документы',doc,'projects'));ln=grouped('Данные приложений и кэши',lib,'applications');ln['note']+=' Containers и Group Containers исключены после повторных зависаний; их размер не подтверждён.';nodes.append(ln)
    singles={'.codex':('Codex','codex'),'.cache':('Кэши .cache','caches'),'miniconda3':('Miniconda','other'),'Downloads':('Загрузки','downloads')}
    for key,(name,col) in singles.items():
        r=next((r for r in scans if r['path']==str(HOME/key)), {'bytes':None})
        if r['bytes'] is not None:nodes.append(directory(name,r['bytes'],r['groups'],r['path'],col,'Нижняя оценка.' if r['status']!='measured' else ''))
    other=[r for r in scans if str(Path(r['path']).parent)==str(HOME) and Path(r['path']).name not in singles];nodes.append(grouped('Прочие файлы пользователя',other))
    app=next((r for r in scans if r['path']=='/System/Volumes/Data/Applications'), {'bytes':None})
    if app['bytes'] is not None:nodes.append(directory('Установленные приложения',app['bytes'],app['groups'],app['path'],'applications','Измеренная часть /Applications.'))
    sy=[r for r in scans if str(Path(r['path']).parent)=='/System/Volumes/Data' and r!=app];nodes.append(grouped('Системные каталоги и инструменты',sy))
    nodes.append(leaf('Не удалось распределить',data-known,note='Расчётный остаток: недоступные/исключённые области, общие блоки APFS и изменения во время замера. Не является найденными удаляемыми файлами.'))
    sy=leaf('macOS, системные тома и APFS',after['CapacityCeiling']-after['CapacityFree']-data)
    sy['children']=[leaf(v['Name'],v['CapacityInUse']) for v in after['Volumes'] if 'Data' not in v.get('Roles',[])]
    rem=sy['bytes']-sum(n['bytes'] for n in sy['children'])
    if rem>0:sy['children'].append(leaf('Метаданные APFS',rem))
    nodes.extend([sy,leaf('Отдельные служебные разделы',physical-after['CapacityCeiling'],note='Загрузка, восстановление и резерв их разделов.'),leaf('Свободное место',after['CapacityFree'],'free','Свободное пространство общего контейнера APFS.')])
    root=leaf('Весь диск',physical);root['children']=nodes
    snapshot=finish({'time':now(),'started':started,'physical':physical,'free':after['CapacityFree'],'freeBefore':before['CapacityFree'],'tree':root,'status':'partial','limitations':'Размеры папок — оценки выделенных блоков. APFS-клоны и жёсткие ссылки между отдельными обходами могут влиять на суммы. Облако, другие устройства, секретные каталоги и симлинки исключены. Containers и Group Containers недоступны для ограниченного обхода.','source':'Свежий ограниченный обход метаданных'})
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
    recent=sorted(history.glob('*.json'))[-30:];snaps=[finish(json.loads(p.read_text())) for p in recent]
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
