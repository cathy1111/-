"""User-maintained, vehicle-scoped subject aliases bound to an exact outline revision."""
import csv,hashlib,io,re
from pathlib import Path
from record_groups import atomic_json
HEADERS=['车辆','记录表名称','大纲序号','大纲SHA256']

def fingerprint(root):
    p=Path(root)/'outline_aliases.csv'
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ''

def read(root):
    p=Path(root)/'outline_aliases.csv'
    if not p.is_file():return []
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def put(root,bank,vehicle,title,number):
    import vehicle_outlines as vo
    import outline_catalog as oc
    vehicle=vo.vehicle_key(vehicle);title=str(title).strip();number=oc.normalize_number(number)
    if not title or title=='未知':raise ValueError('请填写记录表的实际名称')
    _,cat=bank.select(vehicle)
    if cat is None or number not in {e.number for e in cat.entries}:raise ValueError('编号不在该车当前大纲中，请先导入正确大纲')
    rows=[r for r in read(root) if (r['车辆'],oc.normalized_name(r['记录表名称']))!=(vehicle,oc.normalized_name(title))]
    rows.append(dict(zip(HEADERS,[vehicle,title,number,cat.sha256])))
    stream=io.StringIO(newline='');w=csv.DictWriter(stream,HEADERS);w.writeheader();w.writerows(rows)
    target=Path(root)/'outline_aliases.csv';temporary=target.with_suffix('.csv.part');temporary.write_text(stream.getvalue(),encoding='utf-8-sig');temporary.replace(target)

def match(root,vehicle,title,catalog):
    import outline_catalog as oc
    import vehicle_outlines as vo
    try:vehicle=vo.vehicle_key(vehicle)
    except ValueError:return None
    family=re.match('[A-Z]+',vehicle).group();key=oc.normalized_name(title)
    rows=[r for r in read(root) if r.get('车辆') in [vehicle,family] and oc.normalized_name(r.get('记录表名称',''))==key]
    exact=[r for r in rows if r.get('车辆')==vehicle]
    if exact:rows=exact
    if not rows:return None
    valid={r.get('大纲序号') for r in rows if r.get('大纲SHA256')==catalog.sha256 and r.get('大纲序号') in {e.number for e in catalog.entries}}
    if len(valid)==1 and all(r.get('大纲SHA256')==catalog.sha256 for r in rows):return oc.Match(next(iter(valid)),'人工维护的车辆科目别名匹配')
    return oc.Match('','别名已失效或冲突，请按当前大纲重新维护')

def show_editor(parent,root):
    import tkinter as tk
    from tkinter import ttk,messagebox
    from vehicle_outlines import VehicleBank
    root=Path(root);bank=VehicleBank.load(root/'outlines')
    if not bank:messagebox.showinfo('尚无大纲','请先从①导入车辆大纲',parent=parent);return
    window=tk.Toplevel(parent);window.title('车辆科目别名：按真实大纲指定归属');window.geometry('780x470')
    ttk.Label(window,text='只建立你确认的对应关系；不生成新的正式编号。替换大纲后旧对应关系自动失效。',wraplength=740).pack(padx=12,pady=12)
    fields={}
    for key,label in [('vehicle','车辆类别或完整车号，如C或C203'),('title','原始记录表名称，如配重明细表')]:
        ttk.Label(window,text=label).pack(anchor='w',padx=12);var=tk.StringVar();ttk.Entry(window,textvariable=var).pack(fill='x',padx=12);fields[key]=var
    ttk.Label(window,text='该车辆当前大纲科目').pack(anchor='w',padx=12,pady=(10,0));selected=tk.StringVar();combo=ttk.Combobox(window,textvariable=selected,state='readonly');combo.pack(fill='x',padx=12)
    def refresh(*args):
        _,cat=bank.select(fields['vehicle'].get());combo['values']=[e.number+' | '+e.name for e in cat.entries] if cat else [];selected.set('')
    fields['vehicle'].trace_add('write',refresh)
    feedback=tk.StringVar();ttk.Label(window,textvariable=feedback,wraplength=740).pack(padx=12,pady=12)
    def save():
        try:
            put(root,bank,fields['vehicle'].get(),fields['title'].get(),selected.get().split(' | ')[0]);feedback.set('已保存。点击③重新处理即可应用；已有OCR检查点可复用。')
        except Exception as exc:messagebox.showerror('不能保存',str(exc),parent=window)
    ttk.Button(window,text='保存对应关系',command=save).pack(pady=12)
