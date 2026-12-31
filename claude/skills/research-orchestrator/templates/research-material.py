"""Bounded evidence projection for a reserved review. No scheduler state, source execution or network."""
from collections import Counter, defaultdict
import hashlib
import json
import math
import re
from pathlib import Path
import lemvo_common as lc

_ev = lc.load_sibling(__file__, 'research-evidence.py')
_delivery = lc.load_sibling(__file__, 'job-delivery.py')


def reviewable(doc):
    """Apply the controller's existing validity semantics at projection boundaries."""
    return (isinstance(doc, dict) and bool(doc) and 'delivery_uid' not in doc
            and not _delivery.candidate_only(doc)
            and not any(doc.get(k) for k in ('invalid', 'invalid_observation', 'dry_run', 'engine_rc'))
            and not _ev.pending(doc) and not _ev.invalid(doc))

# Limits on I/O and rendering, not on experiments or scientific choices.
MAX_FILE, MAX_READ = 6 << 20, 48 << 20
_PRIVATE = re.compile(r'(?i)passw|secret|credential|token|private_key|api_key|account|user_id|sample_id')
_LABEL = re.compile(r'[A-Za-z0-9_+-][A-Za-z0-9_+=.-]{0,53}')


def packed(x):
    return json.dumps(x, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def size(x):
    return len(packed(x).encode('utf8'))


def number(x):
    return type(x) in (int, float) and abs(x) < 1e15 and math.isfinite(x)


def label(x):
    if isinstance(x, str) and _LABEL.fullmatch(x) and not _PRIVATE.search(x) and not re.search(r'[0-9]{7}|[a-fA-F0-9]{16}', x):
        return x
    return ''


def _blob(name, remaining):
    if not isinstance(name, str) or len(name) > 510 or _PRIVATE.search(name) or ':' in name:
        return
    p = Path(name)
    if (p.is_absolute() or p.drive or p.suffix not in ('.json', '.jsonl')
            or any(x.startswith('.') for x in p.parts)
            or p.parts[:1] in [('turns',), ('data',), ('datasets',), ('models',)]
            or p.parts[:2] == ('logs','batches')):
        return
    base = Path.cwd()
    fp = base / p
    try:
        if not fp.is_file() or fp.resolve() != fp:
            return
        st = fp.stat()
        cap = min(MAX_FILE, remaining)
        if st.st_nlink != 1 or not 0 < st.st_size <= cap:
            return
        with fp.open('rb') as f:
            data = f.read(st.st_size+1)
        if len(data) != st.st_size or fp.stat().st_mtime_ns != st.st_mtime_ns or fp.resolve() != fp:
            return
        return data
    except (OSError, ValueError, RuntimeError):
        return


def current(proof):
    """Compare exactly the anchored inputs on pickup, not freshly inferred replacements."""
    if not isinstance(proof, dict) or not 0 < len(proof) <= 160:
        return False
    remaining = MAX_READ
    for name, digest in proof.items():
        b = _blob(name, remaining)
        if not b or hashlib.sha256(b).hexdigest() != digest:
            return False
        remaining -= len(b)
    return True


def read(name, valid, book, cutoff=None):
    raw = _blob(name, book['left'])
    if not raw:
        return
    book['left'] -= len(raw)
    try:
        if cutoff is not None and Path(name).stat().st_mtime >= cutoff + 1:
            return
        if name.endswith('.jsonl'):
            lines = raw.splitlines()
            if len(lines) > 20000:
                return
            doc = [json.loads(line) for line in lines if line.strip()]
        else:
            doc = json.loads(raw)
        if isinstance(doc, list):
            doc = {'rows':doc}
        if isinstance(doc, dict) and valid(doc) and not doc.get('invalid_observation'):
            return doc, hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError, TypeError, UnicodeError, OverflowError, RecursionError):
        pass


def _parts(doc):
    receipts = doc.get('job_receipts')
    if not isinstance(receipts, dict):
        return []
    names = []
    for row in receipts.values():
        if (not reviewable(row) or row.get('rc') != 0 or row.get('status') not in ('completed','succeeded')
                or any(row[k] != doc[k] for k in ('attempt_uid','protocol_id','run_uid','run_id','prereg_spec_sha256')
                       if k in row and k in doc)
                or row.get('script_sha256',doc.get('runner_sha256')) != doc.get('runner_sha256',row.get('script_sha256'))):
            return []
        refs = row.get('completed_cells') or row.get('result_files')
        if (not isinstance(refs,list) or not refs or not all(isinstance(x,str) for x in refs)
                or row.get('n_completed_cells',len(refs)) != len(refs)):
            return []
        names.extend(refs)
    return names if 0 < len(names) <= 128 and len(set(names)) == len(names) else []


def _bound(doc, child):
    hashes = {k:v for k,v in doc.items() if k.endswith('_sha256') and isinstance(v,str) and re.fullmatch('[0-9a-f]{64}',v)}
    if 'runner_sha256' in hashes:
        hashes.setdefault('script_sha256',hashes['runner_sha256'])
    common = set(hashes).intersection(child)
    return (child.get('status') in ('completed','succeeded')
            and bool(common.intersection(('script_sha256','runner_sha256','implementation_sha256')))
            and all(hashes[k] == child[k] for k in common)
            and all(doc[k] == child.get(k) for k in ('attempt_uid','run_uid','run_id','protocol_id') if k in doc))


def _rowsets(doc):
    for key, rows in doc.items():
        if (key in ('records','observations','trials','episodes','samples') or key.startswith('rows')
                or key.endswith('_rows')) and isinstance(rows,list) and rows and all(isinstance(r,dict) for r in rows):
            yield rows


def _operation(v):
    # No prompt, free text or argument string leaves the reader.
    if isinstance(v, str):
        m = re.fullmatch(r'([A-Za-z_]\w{0,31})\(([0-9]{1,3})\)', v)
        if m and label(m.group(1)):
            return m.groups()
    return None


def _category(value, mapping):
    if number(value) and int(value)==value and abs(value)<=99:
        return str(value)
    if isinstance(value,(str,bool,int)) and len(str(value))<=64 and len(mapping)<256:
        return mapping.setdefault((type(value),value),'c%d'%(len(mapping)+1))
    return '?'


def _sequences(parts, prefixes):
    """Use only a declared boundary. Never infer causality from a shared prefix."""
    data,units,codes,ops = defaultdict(Counter),set(),{},set()
    for doc in parts:
        group = label(doc.get('group'))
        n = doc.get('prefix_steps',prefixes.get(group, prefixes.get('')))
        if type(n) is not int or not 0 < n <= 256:
            continue
        arm = label(doc.get('arm') or doc.get('condition')) or group
        for rows in _rowsets(doc):
            for row in rows:
                seq = row.get('action_seq',row.get('actions'))
                if not isinstance(seq,list) or not n<=len(seq)<=2048:
                    continue
                if not reviewable(row):
                    return
                visited = defaultdict(set)
                for val in seq[:n]:
                    pair = _operation(val)
                    if pair:
                        visited[pair[0]].add(pair[1])
                for op,ids in visited.items():
                    if not 2<=len(ids)<=8:
                        continue
                    actions=[x[1] for x in map(_operation,seq[n:]) if x and x[0]==op and x[1] in ids]
                    by = next((row[k] for k in ('condition','cf_type','stratum','split') if k in row),None)
                    axis = label(by) or (_category(by,codes) if by is not None else '')
                    key=(op,arm,axis)
                    count=data[key]
                    count['n']+=1
                    count['first/'+(actions[0] if actions else 'none')]+=1
                    count.update('ever/'+a for a in set(actions))
                    for field in ('success','score','reward'):
                        if number(row.get(field)):
                            count[field]+=row[field]
                            count['with_'+field]+=1
                            break
                    ops.update((op,v) for v in ids)
                    unit=row.get('pair_idx',row.get('source_id'))
                    if unit is not None:
                        units.add(str(unit))
    if not data or len(data)>160:
        return
    ids=sorted(set(i for op,i in ops))
    fields=['n']+['first/'+i for i in ids]+['first/none']+['ever/'+i for i in ids]
    metric=next((k for k in ('success','score','reward') if all(v['with_'+k]==v['n'] for v in data.values())),None)
    if metric:
        fields.append(metric)
    output={}
    for (op,arm,axis),r in sorted(data.items()):
        output.setdefault(op,{}).setdefault(arm,{})[axis or 'all']=[r[k] if k!=metric else round(r[k]/r['n'],4) for k in fields]
    if metric:
        fields[-1]='avg/'+metric
    return dict(after_declared_prefix='first and any revisit by action, arm, stratum',
                distinct_unit_labels=len(units) or None,columns=fields,counts=output)


def _records(rows):
    """Paired outcomes, counts and conditional variation without exporting unit IDs."""
    if not 2<=len(rows)<=20000:
        return
    first=rows[0]
    method=next((k for k in ('method','arm','policy','variant','condition') if k in first),None)
    if not method:
        return
    # A pooled comparison can reverse a ranking if the arms cover different subsets.
    for field in ('dataset_id','dataset','split','protocol_id','regime','eval_condition','budget','condition'):
        if field == method or not any(field in r for r in rows):
            continue
        groups = defaultdict(list)
        for row in rows:
            key = row.get(field)
            value = label(key) or (str(key) if number(key) else '')
            if not value or len(groups)>16:
                return
            groups[value].append(row)
        if len(groups)>1:
            scoped = {k:_records(v) for k,v in groups.items()}
            return {field:scoped} if all(scoped.values()) else None
    group=defaultdict(list)
    for r in rows:
        key=label(r.get(method))
        if not key or len(group)>24:
            return
        group[key].append(r)
    if any(len(v)<2 for v in group.values()):
        return
    fields=[k for k in first if label(k) and not k.endswith(('_id','_idx')) and k!='id'
            and all(number(r.get(k)) for r in rows)][:12]
    if not fields:
        return
    unit=next((k for k in ('source_id','unit_id','pair_idx','cluster_id') if all(
        type(r.get(k)) in (int,str) and str(r[k]).strip() for r in rows)),None)
    out={'by':method,'averages':fields,'values':{k:[round(sum(r[f] for r in g)/len(g),5) for f in fields] for k,g in group.items()},
         'rows':{k:len(g) for k,g in group.items()}}
    if unit:
        ids=[{r[unit] for r in g} for g in group.values()]
        out.update(distinct_units=len(set.union(*ids)),common_units=len(set.intersection(*ids)))
    # Expose contingency counts, including disagreement. Categorical values are local aliases.
    response=next((k for k in ('decision','action','choice','prediction','predicted') if k in first),None)
    if response:
        categories={}
        for field in list(first)[:32]:
            if (not label(field) or field in (method,unit,response,'score','reward','id')
                    or field.endswith(('_id','_idx'))):
                continue
            code,answers={},{}
            sets={}
            for k,g in group.items():
                counts=Counter((_category(r.get(field),code),_category(r.get(response),answers)) for r in g)
                if len(counts)>20 or any('?' in c for c in counts):
                    break
                sets[k]={'/'.join(c):v for c,v in sorted(counts.items())}
            if len(sets)==len(group) and len(sets)>0:
                categories[field+'/'+response]=sets
        if categories:
            out['cross_counts']=categories
    return out

def _cells(rows):
    """Summarize repeated reported intervals. Never combine them into a new significance test."""
    common = set(rows[0])
    for row in rows:
        common.intersection_update(row)
    intervals, means = {}, {}
    for key in sorted(common):
        if not label(key) or not all(isinstance(r[key],dict) for r in rows):
            continue
        group=[r[key] for r in rows]
        if not all(reviewable(item) for item in group):
            continue
        for field in group[0]:
            if not label(field):
                continue
            values=[r.get(field) for r in group]
            if (field.endswith('_ci') and all(isinstance(v,list) and len(v)==2 and
                    all(number(a) for a in v) and v[0]<=v[1] for v in values)):
                intervals[key+'/'+field]=[sum(v[0]>0 for v in values),sum(v[1]<0 for v in values),len(values)]
            elif all(reviewable(v) for v in values):
                line={}
                for metric in list(values[0])[:12]:
                    if label(metric) and all(number(v.get(metric)) for v in values):
                        line[metric]=round(sum(v[metric] for v in values)/len(values),5)
                if line:
                    means.setdefault(key,{})[field]=line
    out={}
    if intervals:
        out['CI_above_below_total']=intervals
    for key,t in means.items():
        cols=list(next(iter(t.values())))
        if len(t)>1 and all(set(v)==set(cols) for v in t.values()):
            out['cell_means/'+key]={'columns':cols,'rows':{k:[v[c] for c in cols] for k,v in t.items()}}
    return out


def _nested(doc, focus):
    """Preserve matched cells across a change of sign, plus coverage of the family."""
    effects=defaultdict(dict)
    totals=defaultdict(list)
    nodes=[0]
    def visit(o,path):
        if len(path)>12 or nodes[0]>=40000 or not reviewable(o):
            return
        nodes[0]+=1
        if len(path)>1 and number(o.get('mean')) and number(o.get('ci95')) and o['ci95']>=0:
            effects[path[-1]][path[:-1]]=(o['mean'],o['ci95'])
        for k,v in list(o.items())[:160]:
            if not label(k):
                continue
            if isinstance(v,dict):
                visit(v,path+(k,))
            elif number(v) and re.fullmatch(r'n_(?:source|unit|cluster)[a-z_]*',k):
                totals[k].append(v)
    visit(doc,())
    out={}
    if totals:
        out['reported_counts_min_max_not_union']={k:[min(r),max(r)] for k,r in totals.items()}
    candidates=[]
    for family,values in effects.items():
        if len(values)<2 or len(values)>1024:
            continue
        cells={}
        for p,(mean,ci) in values.items():
            for j in range(len(p)):
                key=(j,p[:j]+('*',)+p[j+1:])
                a,b=cells.get(key,(p,p))
                cells[key]=(min(a,p,key=lambda x:values[x][0]),max(b,p,key=lambda x:values[x][0]))
        ranks=[]
        for (j,mask),(a,b) in cells.items():
            low,li=values[a]
            high,hi=values[b]
            if low<0<high:
                ranks.append((min(-low-li,high-hi),high-low,j,mask,a,b))
        if ranks:
            rank,_,j,mask,a,b=max(ranks)
            matched = any(family.lower() in name.lower() for name in focus)
            candidates.append(((matched, rank),family,{'cells':len(values),'opposite_pairs_at_extremes':len(ranks),
                'axis':'/'.join(mask),
                'mean_ci95':{x[j]:[round(v,6) for v in values[x]] for x in (a,b)}}))
    if candidates:
        out['exploratory_sign_changes']={k:v for _,k,v in sorted(candidates,reverse=True)[:4]}
    return out


def project(refs, valid, metrics=None, bound_source=None, cutoffs=None):
    """Read explicitly declared outputs. Return complete comparisons, plus a local content proof."""
    focus=[str(x.get('metric_name') or x.get('name') or '')[:128]
           for x in (metrics if isinstance(metrics,list) else [])[:32] if isinstance(x,dict)]
    book={'left':MAX_READ}
    parents={}
    for name in dict.fromkeys(n for n in refs[:48] if isinstance(n,str)):
        got=read(name,valid,book,(cutoffs or {}).get(name))
        if got:
            parents[name]=got
    proof={}
    proposed=[]
    for i,(name,(doc,digest)) in enumerate(parents.items(),1):
        children=_parts(doc)
        stamp={name:digest}
        if children:
            bound=[]
            parent=Path(name).parent
            if parent == Path('.'):
                continue
            for file in children:
                if parent not in Path(file).parents:
                    break
                got=read(file,valid,book,(cutoffs or {}).get(name))
                if not got or not _bound(doc,got[0]):
                    break
                bound.append(got[0])
                stamp[file]=got[1]
            if len(bound)!=len(children):
                continue
            prefixes={}
            for other,(spec,h) in parents.items():
                if h in (doc.get('prereg_spec_sha256'),doc.get('spec_sha256')):
                    for k,v in spec.items():
                        if k.endswith('_prefix_steps'):
                            prefixes[k[:-13]]=v
                    stamp[other]=h
            table=_sequences(bound,prefixes)
            if table:
                proposed.append((0,i,'events',table,stamp))
        for ri,rows in enumerate(_rowsets(doc)):
            if len(rows)>20000 or any(not valid(row) for row in rows):
                continue
            table=_records(rows) or _cells(rows)
            if table:
                proposed.append((1,i,'rows%d'%ri,table,stamp))
        if not children:
            for role,table in _nested(doc,focus).items():
                proposed.append((2,i,role,table,stamp))
    out={}
    if bound_source:
        for name,(doc,digest) in parents.items():
            hashes={doc[k] for k in ('script_sha256','runner_sha256','implementation_sha256')
                    if isinstance(doc.get(k),str) and re.fullmatch('[0-9a-f]{64}',doc[k])}
            clues=bound_source(hashes) if hashes else None
            if clues:
                out['source_at_settlement']=clues
                proof[name]=digest
                break
    for _,idx,role,page,stamp in sorted(proposed,key=lambda x:x[:3]):
        key='A%d/%s'%(idx,role)
        candidate=dict(out)
        candidate[key]=page
        if size(candidate)<=2050:
            out=candidate
            proof.update(stamp)
    return out,proof
