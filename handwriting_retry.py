"""Bounded, labelled-cell retries; image variants are evidence, never an answer lookup."""
import re,json
from io import BytesIO
from pathlib import Path
from PIL import Image,ImageOps,ImageEnhance
SHAPES=['官宫宜宣定宦空','厅斤后厂万庁','北水业此','河何佰','场埸','淖绰','阳杨阴','藏葳臧蔵','南甫','山汕']

def merge_boxes(old,new):
    merged=list(old)
    for box in new:
        if not any(box.text==b.text and max(abs(box.x0-b.x0),abs(box.y0-b.y0),abs(box.x1-b.x1),abs(box.y1-b.y1))<8 for b in merged):merged.append(box)
    return sorted(merged,key=lambda b:(b.y0,b.x0))

def variants(image):
    image=image.convert('RGB');gray=ImageOps.autocontrast(ImageOps.grayscale(image))
    yield 'original',image
    yield 'gray-contrast',ImageEnhance.Contrast(gray).enhance(1.5).convert('RGB')
    import numpy as np
    data=np.array(image);dark=np.array(gray)<140
    rows=np.where(dark.mean(axis=1)>.88)[0];cols=np.where(dark.mean(axis=0)>.90)[0]
    if len(rows) or len(cols):
        for offset in [-1,0,1]:
            data[np.clip(rows+offset,0,data.shape[0]-1),:]=255
            data[:,np.clip(cols+offset,0,data.shape[1]-1)]=255
        yield 'grid-clean',Image.fromarray(data)
    factor=min(1.6,3000/max(image.size))
    if factor>1:yield 'upscale',image.resize((round(image.width*factor),round(image.height*factor)),Image.Resampling.BICUBIC)

def weighted_distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[float(i)]
        for j,y in enumerate(b,1):
            cost=0 if x==y else (.3 if any(x in group and y in group for group in SHAPES) else 1)
            nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+cost))
        row=nxt
    return row[-1]

def canonical(kind,text,policy,family_ok=False):
    import split_experiments as app
    import batch_constraints as bc
    label={'date':app.DATE_LABEL,'place':app.PLACE_LABEL,'vehicle':app.VEHICLE_LABEL}[kind]
    text=app.compact_text(text);m=label.search(text)
    if m:text=text[m.end():]
    text=app.ALL_FIELD_LABELS.split(text,maxsplit=1)[0]
    if kind=='date':return bc.date(app.normalized_date_value(text),policy)[0]
    if kind=='vehicle':
        parsed=app.parse_vehicle_value(text)
        if not parsed and re.fullmatch(r'[A-F][0-9OIL]{2,6}',text) and any(c.isdigit() for c in text):parsed=text
        if family_ok and re.fullmatch(r'[A-F](?:[0-9OIL]{2,6})?',parsed):return parsed[:1]+parsed[1:].replace('O','0').replace('I','1').replace('L','1')
        return bc.vehicle(parsed,policy)[0]
    from location_catalog import resolve,load
    text=resolve(text,load())[0];value=bc.place(text,policy)[0]
    if value or not policy.get('enabled'):return value
    ranked=sorted((weighted_distance(bc.norm(text),p),p) for p in policy['places'] if len(p)>=4 and len(bc.norm(text))>=4 and re.findall(r'\d+',p)==re.findall(r'\d+',text))
    return ranked[0][1] if ranked and ranked[0][0]<=.65 and (len(ranked)<2 or ranked[1][0]-ranked[0][0]>=.4) else ''

def consensus(readings):
    fine=[r for r in readings if r.get('source')!='fast' and r.get('value') and r.get('score',0)>=.60]
    values={r['value'] for r in fine}
    if len(values)>1:return '', '多种图像读数冲突'
    if len(values)==1:
        value=next(iter(values));votes=[r for r in readings if r.get('value')==value]
        if max(r['score'] for r in fine)>=.92 or (len({r['source'] for r in votes})>=2 and max(r['score'] for r in fine)>=.80):return value,'字段补识别通过'
    return '', '字段补识别证据不足'

def fragments(result):
    rows=[]
    def walk(obj):
        if isinstance(obj,(list,tuple)):
            if len(obj)==2 and isinstance(obj[0],str) and isinstance(obj[1],(float,int)):rows.append((obj[0],float(obj[1])))
            else:
                for item in obj:walk(item)
    walk(result)
    return rows

def cell_rect(page,boxes,anchor):
    import fitz
    import split_experiments as app
    h=max(anchor.y1-anchor.y0,1)
    # Printed grid geometry gives a value-only cell, excluding the label itself.
    import numpy as np
    pix=page.get_pixmap(matrix=fitz.Matrix(2.5,2.5),alpha=False)
    image=np.frombuffer(pix.samples,dtype=np.uint8).reshape(pix.height,pix.width,3)
    dark=image.mean(axis=2)<160;horizontal=np.where(dark.mean(axis=1)>.30)[0]
    above=[int(y) for y in horizontal if anchor.y0-8*h<y<anchor.y0-2]
    below=[int(y) for y in horizontal if anchor.y1+2<y<anchor.y1+8*h]
    if above and below:
        top,bottom=max(above),min(below)
        if bottom-top>8:
            columns=np.where(dark[top+3:bottom-2].mean(axis=0)>.80)[0]
            borders=[]
            for x in columns:
                if not borders or x-borders[-1]>3:borders.append(int(x))
            right_of_label=[x for x in borders if x>anchor.x0+h*.3]
            if len(right_of_label)>=2 and right_of_label[1]-right_of_label[0]>h:
                return fitz.Rect((right_of_label[0]+3)/2.5,(top+3)/2.5,(right_of_label[1]-3)/2.5,(bottom-3)/2.5)&page.rect
    right=min(page.rect.width*2.5,anchor.x1+22*h)
    for b in boxes:
        if b is not anchor and b.x0>anchor.x1 and app.ALL_FIELD_LABELS.search(app.compact_text(b.text)) and abs((b.y0+b.y1-anchor.y0-anchor.y1)/2)<=h*1.5:right=min(right,b.x0)
    return fitz.Rect(max(0,anchor.x0)/2.5,max(0,anchor.y0-h*.65)/2.5,right/2.5,min(page.rect.height,(anchor.y1+h*1.1)/2.5))&page.rect

def improve_fields(page,boxes,current,engine,debug_dir,index,kinds=None,family_ok=False):
    import split_experiments as app
    import batch_constraints as bc
    import numpy as np
    policy=bc.load();output=dict(current);audit={};notes=[]
    for kind in (kinds or ['date','vehicle','place']):
        label={'date':app.DATE_LABEL,'vehicle':app.VEHICLE_LABEL,'place':app.PLACE_LABEL}[kind]
        anchors=sorted([b for b in boxes if label.search(app.compact_text(b.text))],key=lambda b:b.y0)
        if not anchors:continue
        anchor=anchors[0];existing=canonical(kind,current.get(kind,''),policy,family_ok)
        if existing:output[kind]=existing
        # Stable high-confidence values keep the fast path; unresolved/coarsely read handwriting is retried.
        if existing and anchor.confidence>=.97 and app.compact_text(current.get(kind,'')) in app.compact_text(anchor.text):continue
        rect=cell_rect(page,boxes,anchor)
        if rect.is_empty:continue
        image=Image.open(BytesIO(page.get_pixmap(matrix=__import__('fitz').Matrix(4,4),clip=rect,alpha=False).tobytes('png'))).convert('RGB')
        readings=[{'text':current.get(kind,''),'value':existing,'score':anchor.confidence,'source':'fast'}] if existing else []
        for tag,variant in variants(image):
            parts=fragments(engine.ocr(np.array(variant),det=False,cls=True))
            if parts:
                text=''.join(t for t,s in parts);score=min(s for t,s in parts);value=canonical(kind,text,policy,family_ok)
                readings.append({'source':tag,'text':text,'score':score,'value':value})
            if debug_dir:
                folder=Path(debug_dir)/'handwriting';folder.mkdir(parents=True,exist_ok=True);variant.save(folder/('page-'+str(index+1)+'-'+kind+'-'+tag+'.png'))
            chosen,reason=consensus(readings)
            if tag=='gray-contrast' and chosen:break
        chosen,reason=consensus(readings)
        fine_values={r['value'] for r in readings if r['source']!='fast' and r.get('value') and r.get('score',0)>=.60}
        if chosen:output[kind]=chosen
        elif len(fine_values)>1 or (fine_values and fine_values!={existing}):output[kind]=''
        elif existing:output[kind]=existing
        else:output[kind]=''
        if not chosen:notes.append(kind+'：'+reason)
        audit[kind]={'chosen':output.get(kind,''),'reason':reason,'readings':readings}
        if output.get(kind,'')!=current.get(kind,''):notes.append(kind+'：'+reason)
    if debug_dir and audit:
        folder=Path(debug_dir)/'handwriting';folder.mkdir(parents=True,exist_ok=True);(folder/('page-'+str(index+1)+'-readings.json')).write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
    return output,';'.join(notes)
