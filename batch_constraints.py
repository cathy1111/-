"""Closed candidate ranges supplied by the user. Ambiguous OCR is never silently forced."""
import json,re,unicodedata
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def norm(value):return re.sub(r'[\s·.、，,：:]', '',unicodedata.normalize('NFKC',str(value or '')).upper())
def load(path=None):
    p=Path(path) if path else ROOT/'batch_constraints.json'
    if not p.is_file():return {'enabled':False,'vehicles':[],'places':[]}
    return validate(json.loads(p.read_text(encoding='utf-8-sig')))
def validate(data):
    if not isinstance(data,dict):raise ValueError('候选范围配置应为JSON对象')
    out=dict(data);out['enabled']=bool(data.get('enabled',True))
    for field in ['vehicles','places']:
        if not isinstance(data.get(field,[]),list):raise ValueError('候选范围必须是列表')
        out[field]=list(dict.fromkeys(norm(v) for v in data.get(field,[]) if norm(v)))
    if out['enabled'] and (not out['vehicles'] or not out['places']):raise ValueError('启用时请填写车号和地点候选范围')
    if any(not re.fullmatch(r'[A-Z]{1,3}\d{1,6}',v) for v in out['vehicles']):raise ValueError('请填写完整车号，例如A204')
    from datetime import datetime
    for field in ['date_min','date_max']:
        value=out.get(field,'').strip();out[field]=value
        if value:
            if not re.fullmatch(r'\d{8}',value):raise ValueError('日期范围请填YYYYMMDD或留空')
            try:datetime.strptime(value,'%Y%m%d')
            except ValueError:raise ValueError('日期范围无效')
    if out['date_min'] and out['date_max'] and out['date_min']>out['date_max']:raise ValueError('起始日期不能晚于结束日期')
    return out

def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[i]
        for j,y in enumerate(b,1):nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=nxt
    return row[-1]

def vehicle(value,policy=None):
    policy=load() if policy is None else policy;key=norm(value)
    if not policy.get('enabled') or not key:return value,'',[]
    known=policy['vehicles']
    if key in known:return key,'',[]
    # Normalize positional glyph confusions only when they produce a unique listed full ID.
    variants={key}
    if key and key[0] in {'4','3','8','R'}:
        for prefix in {'4':'A','3':'BE','8':'B','R':'AB'}[key[0]]:variants.add(prefix+key[1:])
    variants|={v[:1]+v[1:].replace('O','0').replace('I','1').replace('L','1') for v in list(variants)}
    exact=sorted(set(known)&variants)
    if len(exact)==1:return exact[0],'候选范围校正车号：'+key+'→'+exact[0],exact
    if len(exact)>1:return '','车号待核对：存在多个候选 '+','.join(exact),exact
    candidates=sorted(v for v in known if (not key[:1].isalpha() or v[:1]==key[:1]) and distance(key,v)==1)
    if len(candidates)==1:return candidates[0],'候选范围校正车号：'+key+'→'+candidates[0],candidates
    return '','车号待核对：范围外或候选不唯一；原值='+key+('；候选='+','.join(candidates) if candidates else ''),candidates

def place(value,policy=None):
    policy=load() if policy is None else policy;key=norm(value)
    if not policy.get('enabled') or not key:return value,'',[]
    known=policy['places']
    if key in known:return key,'',[]
    standard=key.replace('省','')
    if standard.endswith('市'):standard=standard[:-1]
    if standard in known:return standard,'统一地点省市后缀：'+key+'→'+standard,[standard]
    # Short names and different site numbers must not be fuzzily substituted.
    digits=re.findall(r'\d+',key)
    candidates=sorted(v for v in known if len(v)>=4 and len(key)>=4 and v[:2]==key[:2] and re.findall(r'\d+',v)==digits and distance(key,v)==1)
    if len(candidates)==1:return candidates[0],'候选范围校正地点：'+key+'→'+candidates[0],candidates
    return '','地点待核对：范围外或候选不唯一；原值='+key+('；候选='+','.join(candidates) if candidates else ''),candidates

def date(value,policy=None):
    policy=load() if policy is None else policy
    if not policy.get('enabled') or not value:return value,''
    if (policy.get('date_min') and value<policy['date_min']) or (policy.get('date_max') and value>policy['date_max']):return '','日期待核对：超出配置范围；原值='+value
    return value,''

def assess(meta,policy=None):
    policy=load() if policy is None else policy
    if not policy.get('enabled'):return meta
    meta.vehicle,note,cars=vehicle(meta.vehicle,policy)
    meta.location_raw,pnote,places=place(meta.location_raw,policy)
    meta.time_code,dnote=date(meta.time_code,policy)
    notes=[n for n in [meta.note,note,pnote,dnote] if n]
    meta.note=';'.join(dict.fromkeys(notes));meta.vehicle_candidates=','.join(cars);meta.place_candidates=','.join(places)
    meta.quality_status='待核对' if not all([meta.vehicle,meta.location_raw,meta.time_code]) else '范围校验通过（不代表OCR必然正确）'
    if not any([meta.vehicle_raw,meta.location_ocr_raw,meta.time_code,meta.vehicle,meta.location_raw]) and not __import__('split_experiments').TITLE_HINT_RE.search(meta.experiment or ''):meta.quality_status='续页信息缺失'
    if meta.time_code:
        from split_experiments import display_time
        meta.time_raw=display_time(meta.time_code[:4],meta.time_code[4:6],meta.time_code[6:])
    else:meta.time_raw=''
    return meta
