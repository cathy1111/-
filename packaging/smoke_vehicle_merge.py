"""Offline actual-model vehicle-only grouping; independent of outline/date/place."""
import sys,tempfile,json,shutil
from pathlib import Path
from argparse import Namespace
import fitz
app=Path(sys.argv[1]).resolve();sys.path.insert(0,str(app))

def make(folder):
    target=folder/'mixed.pdf'
    with fitz.open() as doc:
        for index,car in enumerate(['A205',None,'B201','',None,'C202','A201','F']):
            with fitz.open() as original:
                p=original.new_page(width=595,height=842)
                if car is None:p.insert_text((60,70),'DATA CONTINUATION '+str(index),fontsize=14)
                else:
                    p.insert_text((50,65),'加速性能试验记录表',fontname='china-s',fontsize=18)
                    for x in [45,115,300,370,555]:p.draw_line((x,320),(x,435))
                    for y in [320,378,435]:p.draw_line((45,y),(555,y))
                    for x,y,text in [(50,354,'日期'),(122,354,'2026年11月15日'),(305,354,'环境'),(380,354,'晴'),(50,413,'车辆编号'),(305,413,'地点'),(380,413,'西藏山南')]:p.insert_text((x,y),text,fontname='china-s',fontsize=11)
                    if car:p.insert_text((145,413),car,fontname='hebo',fontsize=17)
                pix=p.get_pixmap(matrix=fitz.Matrix(2,2));scan=doc.new_page(width=595,height=842);scan.insert_image(scan.rect,stream=pix.tobytes('png'))
        doc.save(target)
    return target

def main():
    import tkinter as tk
    from vehicle_splitter_app import VehicleSplitter
    root=tk.Tk();root.withdraw();VehicleSplitter(root);root.update_idletasks();root.destroy()
    from vehicle_merger import cmd_vehicles
    from split_experiments import get_ocr,scan_pdf
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp);pdf=make(folder)
        args=Namespace(input=str(pdf),out=str(folder/'work'),export_out=str(folder/'out'),max_pages=None)
        cmd_vehicles(args)
        report=json.loads((folder/'work/vehicles-summary.json').read_text(encoding='utf-8'));counts={r['vehicle']:r['pages'] for r in report['files']}
        assert counts=={'A':3,'B':1,'C':1,'F':1,'车号待核对':2},counts
        assert report['exported_pages']==8 and report['unknown_pages']==2
        for info in report['files']:
            with fitz.open(info['file']) as doc:assert doc.page_count==info['pages']
        # Verify the shifted metadata row and standalone 日期/地点 also work in normal mode.
        metadata=scan_pdf(pdf,max_pages=1,debug_dir=folder/'metadata',resume_dir=None)[0]
        assert (metadata.vehicle,metadata.time_code,metadata.location_raw)==('A205','20261115','西藏山南'),metadata
        print('OFFLINE_VEHICLE_ONLY_AND_SHIFTED_METADATA_PASS='+json.dumps({'pages':8,'counts':counts,'metadata':['A205','20261115','西藏山南'],'unknown_separated':True}),flush=True)
    get_ocr().close()
if __name__=='__main__':main()
