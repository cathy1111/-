"""Exact, human-confirmed place aliases. No fuzzy or default-place substitution."""
import csv
from pathlib import Path
import re
import unicodedata

def normalized(value):return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(value))).upper()

def load(path=None):
    path=Path(path) if path else Path(__file__).resolve().parent/'locations.csv'
    if not path.is_file():return {}
    mappings={}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream)
        if not {'标准地点','已确认误读'}.issubset(set(reader.fieldnames or [])):raise ValueError('地点词典缺少标准地点/已确认误读列')
        for row in reader:
            name=normalized(row.get('标准地点',''))
            if not name:continue
            values=[name]+[normalized(v) for v in re.split(r'[;；]',row.get('已确认误读','')) if v.strip()]
            for value in values:
                if value in mappings and mappings[value]!=name:raise ValueError('地点别名对应多个标准地点：'+value)
                mappings[value]=name
    return mappings

# Optional local administrative-name snapshot. Absence is never evidence of an overseas place.
from functools import lru_cache
import difflib
import json

@lru_cache(maxsize=4)
def admin_index(path,mtime):
    source=Path(path)
    if not source.exists():return {}
    result={}
    def short(value):
        for ending in ['维吾尔自治区','壮族自治区','回族自治区','自治区','特别行政区','自治州','地区','省','市','盟']:
            if value.endswith(ending):return value[:-len(ending)]
        return value
    for item in json.loads(source.read_text(encoding='utf-8')):
        parts=item['path'];full=''.join(parts);brief=''.join(short(p) for p in parts)
        for key in [item['name'],short(item['name']),full,brief]:
            if len(key)>1:result.setdefault(normalized(key),set()).add(brief)
    return result

def analyze(value,mappings=None,data_path=None):
    mappings=load() if mappings is None else mappings
    key=normalized(value)
    if not key:return {'value':value,'status':'缺失','candidates':[],'note':'地点缺失，需核对'}
    if key in mappings:
        target=mappings[key]
        return {'value':target,'status':'已确认词典纠错' if target!=value else '已确认地点','candidates':[],
                'note':('已确认地点误读修正：'+value+'→'+target) if target!=value else ''}
    source=Path(data_path) if data_path else Path(__file__).resolve().parent/'place_data/china_admin.json'
    index=admin_index(str(source),source.stat().st_mtime_ns if source.exists() else 0)
    if key in index:
        return {'value':value,'status':'行政区划名称命中','candidates':[],
                'note':'命中本地行政区划名称；仅验证名称合理，不证明OCR正确'}
    names=set(mappings.values())|{name for values in index.values() for name in values}
    ranked=sorted(((difflib.SequenceMatcher(None,key,normalized(name)).ratio(),name) for name in names),key=lambda pair:(-pair[0],pair[1]))
    candidates=[name for score,name in ranked if score>=.55 and abs(len(name)-len(key))<=3][:5]
    note='地点待核对：本地地点库未命中，不代表境外或无效地点'
    if candidates:note+='；候选（未自动采用）：'+'、'.join(candidates)
    return {'value':value,'status':'待核对','candidates':candidates,'note':note}

# Exact confirmed aliases may change a value; fuzzy candidates never do.
def resolve(value,mappings):
    if not value:return value,''
    report=analyze(value,mappings)
    return report['value'],report['note']

def remember_place(standard,alias='',path=None):
    import io
    path=Path(path) if path else Path(__file__).resolve().parent/'locations.csv'
    standard=normalized(standard);alias=normalized(alias)
    if not standard:raise ValueError('请填写已核实的标准地点')
    rows=[]
    if path.exists():
        with path.open(encoding='utf-8-sig',newline='') as stream:rows=list(csv.DictReader(stream))
    current=load(path)
    for key in [standard,alias]:
        if key and key in current and current[key]!=standard:raise ValueError('地点词条冲突：'+key+' 已对应 '+current[key])
    row=next((r for r in rows if normalized(r['标准地点'])==standard),None)
    if row is None:row={'标准地点':standard,'已确认误读':'','说明':'用户在地点核对窗口确认'};rows.append(row)
    aliases=[v for v in row.get('已确认误读','').replace('；',';').split(';') if v]
    if alias and alias!=standard and alias not in aliases:aliases.append(alias)
    row['已确认误读']=';'.join(aliases)
    output=io.StringIO();writer=csv.DictWriter(output,fieldnames=['标准地点','已确认误读','说明']);writer.writeheader();writer.writerows(rows)
    # Atomic text replacement, preserving old dictionary if writing fails.
    import os,uuid
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('w',encoding='utf-8-sig',newline='') as stream:stream.write(output.getvalue());stream.flush();os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        if temp.exists():temp.unlink()
