"""Vehicle-only recognition and ordered, lossless A-F merged PDF exports."""
import csv,json,re,uuid
from pathlib import Path
from datetime import datetime
from io import BytesIO
import fitz
import numpy as np
from PIL import Image
from record_groups import atomic_json
from scan_checkpoint import hash_file


def family_of(value):
    value=str(value or '').upper().replace('-','').strip()
    m=re.fullmatch(r'([A-F])(?:\d{2,6})?',value)
    return m[1] if m else ''

def read_vehicle(page,index,engine,debug=None):
    import split_experiments as app
    from handwriting_retry import improve_fields,merge_boxes,canonical
    import batch_constraints as bc
    def boxes_from(png,offset=0):
        result=engine.ocr(np.array(Image.open(BytesIO(png)).convert('RGB')),cls=True);out=[]
        for coords,(text,score) in (result[0] if result and result[0] else []):
            xs=[p[0] for p in coords];ys=[p[1]+offset for p in coords]
            out.append(app.OCRBox(min(xs),min(ys),max(xs),max(ys),text,float(score)))
        return out
    boxes=boxes_from(app.render_top_crop(page,top_ratio=.65));raw=app.vehicle_from_boxes(boxes)
    if not raw:
        top=page.rect.height*.72;clip=fitz.Rect(0,top,page.rect.width,page.rect.height)
        boxes=merge_boxes(boxes,boxes_from(page.get_pixmap(matrix=fitz.Matrix(2.5,2.5),clip=clip,alpha=False).tobytes('png'),top*2.5));raw=app.vehicle_from_boxes(boxes)
    # Use the stronger small-cell recognizer in the modern build, without reading date or place.
    class Adapter:
        def ocr(self,arr,cls=True,det=True):
            if not det and hasattr(engine,'_recognize'):return [engine._recognize([arr])]
            return engine.ocr(arr,cls=cls,det=det)
    values,note=improve_fields(page,boxes,{'vehicle':raw},Adapter(),debug,index,kinds=['vehicle'],family_ok=True)
    vehicle=canonical('vehicle',values.get('vehicle',''),bc.load(),family_ok=True)
    if hasattr(engine,'read_metadata') and (not family_of(vehicle) or '证据不足' in note or '冲突' in note):
        full=engine.read_metadata(page,index,debug)
        if family_of(full.vehicle):vehicle=full.vehicle;note='困难页复用完整字段定位取得车号；日期地点不参与车辆分组'
    elif not hasattr(engine,'read_metadata') and ('证据不足' in note or '冲突' in note):vehicle='' 
    header=any(app.VEHICLE_LABEL.search(app.compact_text(b.text)) or app.DATE_LABEL.search(app.compact_text(b.text)) or app.PLACE_LABEL.search(app.compact_text(b.text)) or app.TITLE_HINT_RE.search(app.compact_text(b.text)) for b in boxes)
    meta=app.PageMeta(index,'','','','','','','',vehicle_raw=raw,note=note)
    meta.vehicle=vehicle;meta.quality_status='车辆分类通过' if family_of(vehicle) else ('待核对' if header else '续页信息缺失')
    meta.filename_base='车辆分类-'+(vehicle or '未知')
    return meta

def assign(metas):
    groups={c:[] for c in 'ABCDEF'};groups['车号待核对']=[];previous=None;rows=[]
    for i,meta in enumerate(metas):
        if meta.page_index!=i:raise ValueError('车辆分类页码不连续，停止导出')
        family=family_of(meta.vehicle);inherited=False
        if family:previous=family
        elif meta.quality_status=='续页信息缺失' and previous:family=previous;inherited=True
        else:previous=None;family='车号待核对'
        groups[family].append(i);rows.append({'页码':i+1,'归属车辆':family,'识别车号':meta.vehicle,'原始读数':meta.vehicle_raw,'续页继承':'是' if inherited else '否','备注':meta.note})
    return groups,rows

def cmd_vehicles(args):
    import split_experiments as app
    from outline_manager_backend import InstanceLock
    pdf=Path(args.input).expanduser().resolve();work=Path(args.out).expanduser().resolve()
    if pdf.name.startswith('._') or '__MACOSX' in pdf.parts:raise ValueError('请选择真实PDF')
    work.mkdir(parents=True,exist_ok=True);source_hash=hash_file(pdf)
    print('仅按车辆合并：无需大纲、试验科目、日期或地点。分类完成后分别输出A车.pdf至F车.pdf。',flush=True)
    metas=app.scan_pdf(pdf,top_ratio=.65,max_pages=args.max_pages,debug_dir=work/'vehicle_debug',resume_dir=work/'scan_progress',task_mode='vehicles')
    groups,rows=assign(metas)
    output=Path(args.export_out).expanduser().resolve() if getattr(args,'export_out',None) else work/'out_vehicles'
    batch=output/('车辆汇总_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);batch.mkdir(parents=True,exist_ok=False)
    files=[];covered=set()
    with fitz.open(str(pdf)) as source:
        for family,pages in groups.items():
            if not pages:continue
            name=family+'车' if family in 'ABCDEF' else family;target=batch/(name+'.pdf');temp=target.with_suffix('.part')
            try:
                with fitz.open() as result:
                    for page in pages:result.insert_pdf(source,from_page=page,to_page=page)
                    result.save(str(temp))
                with fitz.open(str(temp)) as test:
                    if test.page_count!=len(pages):raise ValueError('合并PDF页数检查失败')
                temp.replace(target)
            finally:
                if temp.exists():temp.unlink()
            if covered.intersection(pages):raise ValueError('车辆分组包含重复页')
            covered.update(pages);files.append({'vehicle':family,'pages':len(pages),'file':str(target)})
            print('已生成：'+str(target)+'，共'+str(len(pages))+'页',flush=True)
    if covered!=set(range(len(metas))):raise ValueError('车辆分类导出漏页')
    if hash_file(pdf)!=source_hash:raise ValueError('原PDF在处理期间发生改变，请使用原件重新处理')
    with (work/'vehicle-page-map.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['页码','归属车辆','识别车号','原始读数','续页继承','备注']);writer.writeheader();writer.writerows(rows)
    atomic_json(work/'vehicles-summary.json',{'source_sha256':source_hash,'recognized_pages':len(metas),'exported_pages':len(covered),'unknown_pages':len(groups['车号待核对']),'files':files,'output':str(batch)})
    print('车辆分类完成：'+str(len(metas))+'页全部导出；车号待核对'+str(len(groups['车号待核对']))+'页。输出目录：'+str(batch),flush=True)
    return 0
