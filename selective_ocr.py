"""Fast page pass plus recognition of labelled metadata cells. No page-answer lookup."""
import json,os,time,re
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from io import BytesIO
from rapidocr import RapidOCR,OCRVersion
from rapidocr.ch_ppocr_rec import TextRecInput
from field_cell_reader import deskew,grids,value_cell,LABELS
ROOT=Path(__file__).resolve().parent
SHAPES=['藏葳臧蔵','南甫','山汕','官宫宜宣定宦空','厅斤后厂万庁','北水业此','河何佰','场埸','淖绰','阳杨阴']

def weighted_distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[float(i)]
        for j,y in enumerate(b,1):
            cost=0 if x==y else (.3 if any(x in group and y in group for group in SHAPES) else 1)
            nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+cost))
        row=nxt
    return row[-1]

def map_place(text,policy):
    import batch_constraints as bc
    from location_catalog import resolve,load
    value,_=resolve(text,load());direct,note,candidates=bc.place(value,policy)
    if direct:return direct,note,0
    key=bc.norm(value)
    if not policy.get('enabled'):return value,'',0
    if len(key)<4:return '', '地点候选不足',99
    digits=re.findall(r'\d+',key)
    ranked=sorted((weighted_distance(key,v),v) for v in policy['places'] if len(v)>=4 and re.findall(r'\d+',v)==digits)
    if ranked and ranked[0][0]<=.65 and (len(ranked)<2 or ranked[1][0]-ranked[0][0]>=.4):
        return ranked[0][1],'单元格字形与地点候选唯一匹配：'+key+'→'+ranked[0][1],ranked[0][0]
    return '', '地点候选不唯一或差异过大',99

def parse_observation(kind,text,policy):
    import split_experiments as app
    import batch_constraints as bc
    text=app.compact_text(text);match=LABELS[kind].search(text)
    if match:text=text[match.end():]
    if kind=='date':
        value=app.normalized_date_value(text)
        return value,'',0
    if kind=='vehicle':
        value=app.parse_vehicle_value(text)
        if not value and re.fullmatch(r'[A-F][0-9OIL]{2,6}',text) and any(c.isdigit() for c in text):value=text
        corrected,note,candidates=bc.vehicle(value,policy)
        return corrected,note,0 if corrected==value else .3
    return map_place(text,policy)

def decide(kind,observations,policy):
    mapped=[]
    for obs in observations:
        value,note,cost=parse_observation(kind,obs['text'],policy)
        if value:mapped.append(dict(obs,value=value,note=note,cost=cost))
    fine=[o for o in mapped if o['source']!='fast']
    if kind=='date':
        values={o['value'] for o in fine}
        if len(values)==1 and max(o['score'] for o in fine)>=.85:return next(iter(values)),'日期格识别',mapped
        if len(values)>1:return '','日期单元格识别冲突',mapped
        coarse=[o for o in mapped if o['source']=='fast']
        return (coarse[0]['value'],'快速识别日期',mapped) if len({o['value'] for o in coarse})==1 and coarse else ('','日期未确定',mapped)
    if not mapped:return '','字段未确定',mapped
    if not fine and len({o['value'] for o in mapped})==1 and max(o['score'] for o in mapped)>=.9:return mapped[0]['value'],'快速字段识别且候选有效',mapped
    groups={}
    for obs in mapped:groups.setdefault(obs['value'],[]).append(obs)
    ranked=sorted(groups,key=lambda v:-sum(o['score']*(.6 if o['source']=='fast' else 1) for o in groups[v]))
    first=ranked[0];votes=groups[first];score=sum(o['score']*(.6 if o['source']=='fast' else 1) for o in votes)
    second=sum(o['score']*(.6 if o['source']=='fast' else 1) for o in groups[ranked[1]]) if len(ranked)>1 else 0
    detail=[o for o in votes if o['source']!='fast']
    if len(ranked)==1 and detail and max(o['score'] for o in detail)>=.9:return first,'单元格清晰识别',mapped
    if len({o['source'] for o in votes})>=2 and score-second>=.25:
        if kind!='place' or max(o['cost'] for o in votes)<=.65:return first,'多次单元格识别与候选一致',mapped
    return '','单元格候选冲突或证据不足',mapped

class SelectiveOCR:
    def __init__(self,root=None,inference_threads=None):
        self.root=Path(root) if root else ROOT;self.spec=json.loads((self.root/'selective_engine.json').read_text(encoding='utf-8'))
        self.models={k:self.root/v for k,v in self.spec['models'].items()}
        for path in self.models.values():
            if not path.is_file():raise FileNotFoundError('本地OCR模型缺失：'+str(path))
        cv2.setNumThreads(1)
        fonts=[Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/name for name in ['segoeui.ttf','arial.ttf','simsun.ttc']]+[Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')]
        font=next((p for p in fonts if p.is_file()),None)
        if font is None:raise FileNotFoundError('缺少系统TrueType字体；程序不会联网下载')
        self.params={'Det.model_path':str(self.models['det']),'Cls.model_path':str(self.models['cls']),'Rec.model_path':str(self.models['base_rec']),'Global.font_path':str(font),'Global.log_level':'warning','EngineConfig.onnxruntime.intra_op_num_threads':inference_threads or int(self.spec.get('inference_threads',2)),'EngineConfig.onnxruntime.enable_cpu_mem_arena':True,'EngineConfig.onnxruntime.inter_op_num_threads':1}
        self.base=RapidOCR(params=self.params);self.detail=None
    def _detail(self):
        if self.detail is None:
            print('加载本地单元格识别模型（仅识别日期、车号、地点小区域）…',flush=True)
            params=dict(self.params,**{'Rec.model_path':str(self.models['field_rec']),'Rec.ocr_version':OCRVersion.PPOCRV5})
            self.detail=RapidOCR(params=params)
        return self.detail
    def ocr(self,arr,cls=True,det=True):
        output=self.base(arr[:,:,::-1].copy(),use_cls=cls,use_det=det)
        if not output.txts:return [[]]
        if not det:return [[(text,float(score)) for text,score in zip(output.txts,output.scores)]]
        return [[(box.tolist(),(text,float(score))) for box,text,score in zip(output.boxes,output.txts,output.scores)]]
    def _recognize(self,images):
        if not images:return []
        arrays=[cv2.copyMakeBorder(image,12,12,12,12,cv2.BORDER_CONSTANT,value=(255,255,255))[:,:,::-1].copy() for image in images]
        output=self._detail().text_rec(TextRecInput(img=arrays))
        return [(text,float(score)) for text,score in zip(output.txts or [],output.scores)]
    def read_metadata(self,page,index,debug_dir=None,full_precision=False):
        import split_experiments as app
        import batch_constraints as bc
        started=time.perf_counter();image=None
        images=page.get_images(full=True)
        if len(images)==1 and not images[0][1] and not page.rotation and not any(span.get('type')!=3 and span.get('opacity',1)>0 for span in page.get_texttrace()) and not page.get_drawings() and page.first_annot is None:
            rects=page.get_image_rects(images[0][0])
            if len(rects)==1 and (rects[0]&page.rect).get_area()>=page.rect.get_area()*.9:
                image=np.array(Image.open(BytesIO(page.parent.extract_image(images[0][0])['image'])).convert('RGB'))
        if image is None:
            pix=page.get_pixmap(matrix=__import__('fitz').Matrix(2.5,2.5),alpha=False)
            image=np.frombuffer(pix.samples,dtype=np.uint8).reshape(pix.height,pix.width,3).copy()
        limit=int(self.spec.get('max_page_side',4200))
        if max(image.shape[:2])>limit:
            factor=limit/max(image.shape[:2]);image=cv2.resize(image,(round(image.shape[1]*factor),round(image.shape[0]*factor)),interpolation=cv2.INTER_AREA)
        if np.all(image==255):
            meta=app.PageMeta(index,'未知','','','','','','',note='纯白页：跳过OCR，不含可见字段')
            bc.assess(meta);app.refresh_filename(meta);return meta
        image=deskew(image,full=full_precision);height=len(image);boxes=[]
        print('第'+str(index+1)+'页：定位标题和字段…',flush=True)
        def region(y0,y1):
            original_limit=self.base.text_det.limit_side_len
            self.base.text_det.limit_side_len=736 if full_precision else int(self.spec.get('detector_side_len',512))
            try:output=self.base(image[y0:y1,:,::-1].copy())
            finally:self.base.text_det.limit_side_len=original_limit
            if not output.txts:return
            for coords,text,score in zip(output.boxes,output.txts,output.scores):
                coords=coords.copy();coords[:,1]+=y0
                boxes.append((tuple(map(float,[coords[:,0].min(),coords[:,1].min(),coords[:,0].max(),coords[:,1].max()])),text,float(score)))
        region(0,int(height*.32))
        titles=[text.replace(' ','') for box,text,score in boxes if app.TITLE_HINT_RE.search(text.replace(' ',''))]
        title=titles[0] if titles else ''
        observed=lambda kind:any(pattern.search(app.compact_text(text)) for box,text,score in boxes for pattern in [LABELS[kind]])
        if (not title or not all(observed(kind) for kind in LABELS)):
            region(int(height*.29),int(height*.65))
            if not title:
                titles=[text.replace(' ','') for box,text,score in boxes if app.TITLE_HINT_RE.search(text.replace(' ',''))]
                title=titles[0] if titles else ''
        if title and not all(observed(kind) for kind in LABELS):region(int(height*.75),height)
        hm,vm=grids(image);observations={kind:[] for kind in LABELS};cells={};raw_images=[];order=[]
        for kind,pattern in LABELS.items():
            matches=[(box,text,score) for box,text,score in boxes if pattern.search(app.compact_text(text))]
            if not matches:continue
            cell=value_cell(image,matches[0][0],hm,vm)
            if cell is None:
                # Unruled or merged cells: retain an explicitly labelled fast reading.
                box,text,score=matches[0];compact=app.compact_text(text);match=pattern.search(compact)
                tail=compact[match.end():] if match else ''
                tail=app.ALL_FIELD_LABELS.split(tail,maxsplit=1)[0]
                if not tail:
                    h=max(box[3]-box[1],1);cy=(box[1]+box[3])/2
                    nearby=sorted([(b,t,c) for b,t,c in boxes if b[0]>=box[2]-h*.2 and abs((b[1]+b[3])/2-cy)<=h and b[0]-box[2]<=22*h],key=lambda item:item[0][0])
                    parts=[];scores=[]
                    for b,t,c in nearby:
                        if app.ALL_FIELD_LABELS.search(app.compact_text(t)):break
                        parts.append(t);scores.append(c)
                    tail=''.join(parts)
                    if scores:score=min(scores)
                if tail:observations[kind].append({'text':tail,'score':score,'source':'fast'})
                continue
            raw,clean,rect=cell;cells[kind]=cell;left,top,right,bottom=rect
            in_cell=[(box,text,score) for box,text,score in boxes if left<=(box[0]+box[2])/2<=right and top<=(box[1]+box[3])/2<=bottom]
            in_cell.sort(key=lambda item:item[0][0])
            if in_cell:observations[kind].append({'text':''.join(t for b,t,s in in_cell),'score':min(s for b,t,s in in_cell),'source':'fast'})
            raw_images.append(raw);order.append(kind)
        policy=bc.load()
        for kind,(text,score) in zip(order,self._recognize(raw_images)):observations[kind].append({'text':text,'score':score,'source':'cell-raw'})
        # Retry only low-confidence or conflicting fields, not whole pages.
        extra=[];extra_order=[]
        for kind in order:
            value,note,mapped=decide(kind,observations[kind],policy)
            raw_obs=observations[kind][-1]
            agree=(kind!='date' and value and len({o['value'] for o in mapped})==1 and len({o['source'] for o in mapped})>=2)
            if not agree and (not value or raw_obs['score']<.9 or len({o['value'] for o in mapped})>1):
                extra.append(cells[kind][1]);extra_order.append(kind)
        for kind,(text,score) in zip(extra_order,self._recognize(extra)):observations[kind].append({'text':text,'score':score,'source':'cell-clean'})
        gray_images=[];gray_order=[]
        from PIL import ImageOps,ImageEnhance
        for kind in order:
            value,_,_=decide(kind,observations[kind],policy)
            if not value:
                gray=ImageOps.autocontrast(Image.fromarray(cells[kind][0]).convert('L'))
                gray_images.append(np.array(ImageEnhance.Contrast(gray).enhance(1.5).convert('RGB')));gray_order.append(kind)
        for kind,(text,score) in zip(gray_order,self._recognize(gray_images)):observations[kind].append({'text':text,'score':score,'source':'cell-gray'})
        values={};notes=[];audit={}
        for kind in LABELS:
            values[kind],note,mapped=decide(kind,observations[kind],policy);audit[kind]={'chosen':values[kind],'reason':note,'observations':observations[kind],'mapped':mapped}
            if not values[kind] and (title or observations[kind]):notes.append(kind+'：'+note)
        car,date,place=values['vehicle'],values['date'],values['place']
        raw=lambda kind:observations[kind][0]['text'] if observations[kind] else ''
        meta=app.PageMeta(index,title or '未知',car,app.display_time(date[:4],date[4:6],date[6:]) if date else '',date,place,'','',note=';'.join(notes),vehicle_raw=raw('vehicle'),location_ocr_raw=raw('place'),time_ocr_raw=raw('date'))
        bc.assess(meta,policy)
        if not all([car,date,place]) and any(observed(kind) for kind in LABELS):meta.quality_status='待核对'
        app.refresh_filename(meta)
        if not full_precision and (not title or meta.quality_status=='待核对') and (title or any(observations.values())):
            print('第'+str(index+1)+'页快速定位未确定，使用完整精度复核…',flush=True)
            return self.read_metadata(page,index,debug_dir,full_precision=True)
        if debug_dir is not None:
            debug_dir=Path(debug_dir);debug_dir.mkdir(parents=True,exist_ok=True)
            for kind,(raw_image,clean,rect) in cells.items():Image.fromarray(raw_image).save(debug_dir/f'page-{index+1:04d}-{kind}-cell.png')
            (debug_dir/f'page-{index+1:04d}-field-readings.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
        print('第'+str(index+1)+'页字段识别完成，'+str(round(time.perf_counter()-started,2))+'秒',flush=True)
        return meta
    def close(self):pass
