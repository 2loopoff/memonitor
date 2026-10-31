"""Compare bounded metadata observations; never infer growth from partial totals."""
from pathlib import Path
MIN_BYTES = 1_000_000
MAX_ROWS = 2000

def inventory(scans, bases=()):
    roots={}; entries={}
    for scan in scans:
        root=scan['path']; roots[root]={'complete':scan['status']=='measured', 'files_complete':not scan.get('tracking_limited',False), 'typed':'kinds' in scan}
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
            if not covered or not a['complete']:
                result['unverified']+=1;continue
            row.update(status='first_seen',delta=None)
        result['rows'].append(row)
    result['rows'].sort(key=lambda r:r['delta'] if r['delta'] is not None else r['bytes'],reverse=True)
    result['total_rows']=len(result['rows']);result['rows']=result['rows'][:MAX_ROWS]
    return result
