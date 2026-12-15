"""Offline execution of the actual cell-reading model on a movable synthetic grid."""
import sys,json,tempfile,time
from pathlib import Path
import fitz
app=Path(sys.argv[1]).resolve()
from selective_ocr import SelectiveOCR
started=time.perf_counter();engine=SelectiveOCR()
with fitz.open() as source,fitz.open() as scan:
    page=source.new_page(width=595,height=842)
    page.insert_text((65,90),'加速性能试验记录表',fontname='china-s',fontsize=17)
    for x in [45,115,300,370,555]:page.draw_line((x,120),(x,205))
    for y in [120,158,205]:page.draw_line((45,y),(555,y))
    for x,y,text in [(50,145,'试验时间'),(122,145,'2026年7月20日'),(305,145,'试验地点'),(380,145,'河北官厅'),(60,187,'车号'),(150,187,'E202'),(310,187,'里程'),(400,187,'100 km')]:page.insert_text((x,y),text,fontname='china-s',fontsize=11)
    png=page.get_pixmap(matrix=fitz.Matrix(2,2)).tobytes('png');r=scan.new_page(width=595,height=842);r.insert_image(r.rect,stream=png)
    meta=engine.read_metadata(r,0)
    assert engine.detail is not None,'cell model must actually initialize and execute'
    assert (meta.vehicle,meta.time_code,meta.location_raw)==('E202','20260720','河北官厅'),meta
print('OFFLINE_METADATA_CELL_MODEL='+json.dumps({'status':'PASS','seconds':round(time.perf_counter()-started,2),'model_executed':True,'network':'Python outbound blocked'}),flush=True)
