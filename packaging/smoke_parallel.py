"""Real spawned workers, ordered continuation-safe rows, exact reuse and offline exports."""
import sys,json,csv,tempfile,shutil,time
from pathlib import Path

def main():
    app=Path(sys.argv[1]).resolve();sys.path.insert(0,str(app))
    import fitz
    import parallel_scan as ps
    from argparse import Namespace
    from split_experiments import cmd_auto
    from live_export import LiveExporter
    from unittest.mock import patch
    # CI virtual hosts vary; exercise the two-worker path with a bounded test budget.
    ps.resources=lambda:(8,8*1024**3)
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);pdf=root/'scans.pdf';cars=['A201','A202','B201','B202','C201','D201','E202','F201','A203','A204','B203','B204','C202','D202','E201','F202'];images=[]
        with fitz.open() as doc:
            for i,car in enumerate(cars):
                with fitz.open() as source:
                    p=source.new_page(width=595,height=842)
                    p.insert_text((65,90),'加速性能试验记录表',fontname='china-s',fontsize=17)
                    for x in [45,115,300,370,555]:p.draw_line((x,120),(x,205))
                    for y in [120,158,205]:p.draw_line((45,y),(555,y))
                    for x,y,text in [(50,145,'试验时间'),(122,145,'2026年7月20日'),(305,145,'试验地点'),(380,145,'河北官厅'),(60,187,'车号'),(150,187,car),(310,187,'里程'),(400,187,'100 km')]:p.insert_text((x,y),text,fontname='china-s',fontsize=11)
                    png=p.get_pixmap(matrix=fitz.Matrix(2,2)).tobytes('png')
                page=doc.new_page(width=595,height=842);images.append(png);page.insert_image(page.rect,stream=png)
            for i in range(4):
                p=doc.new_page(width=595,height=842);p.insert_image(p.rect,stream=images[i])
            doc.save(pdf)
        started=time.perf_counter()
        args=Namespace(input=str(pdf),out=str(root/'work/current'),export_out=str(root/'out'),version='V011',top_ratio=.4,max_pages=None,outline=None,rescan=False)
        original_accept=LiveExporter.accept
        evidence={'early_export':False}
        def checked_accept(exporter,meta):
            original_accept(exporter,meta)
            if meta.page_index>=2 and list((root/'out').rglob('*.pdf')):evidence['early_export']=True
        with patch.object(LiveExporter,'accept',checked_accept):cmd_auto(args)
        assert evidence['early_export'],'PDF must exist before scan completion'
        with (root/'work/current/preview.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
        assert [x['车号'] for x in rows]==cars+cars[:4],rows
        assert all(x['时间码']=='20260720' and x['试验地点']=='河北官厅' for x in rows),rows
        outputs=list((root/'out').rglob('*.pdf'));assert len(outputs)==20,outputs
        assert all(fitz.open(p).page_count==1 for p in outputs)
        report=json.loads((root/'work/current/batch-summary.json').read_text(encoding='utf-8'))
        assert report['workers']==4 and report['ocr_unique']==16 and report['identical_page_reuse']==4,report
        quality=json.loads((root/'work/current/quality-report.json').read_text(encoding='utf-8'))
        assert quality['covered_pages']==20 and quality['duplicate_pages']==0 and quality['naming_exception_files']==0,quality
        report['quality_report_checked']=True
        report['export_before_scan_completed']=evidence['early_export']
        cmd_auto(args)
        assert len(list((root/'out').rglob('*.pdf')))==20,'Resume must not duplicate live exports'
        report['resume_without_duplicate_exports']=True
        print('REAL_OFFLINE_PARALLEL_EXPORT_PASS='+json.dumps(report),flush=True)
    shutil.rmtree(app/'__pycache__',ignore_errors=True)
if __name__=='__main__':main()
