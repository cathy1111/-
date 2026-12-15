"""Offline Win10 runtime and model checks; never install or modify security settings."""
import json,platform,struct,sys,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def main():
    report={'platform':platform.platform(),'python':sys.version,'bits':struct.calcsize('P')*8}
    try:
        if sys.platform!='win32' or sys.getwindowsversion().major<10:raise RuntimeError('This package requires Windows 10/11 x64, not Windows 7.')
        if report['bits']!=64:raise RuntimeError('64-bit Windows required')
        import tkinter,numpy
        from PIL import Image,ImageDraw
        root=tkinter.Tk();root.withdraw();root.update_idletasks();root.destroy()
        from selective_ocr import SelectiveOCR
        engine=SelectiveOCR();image=Image.new('RGB',(600,120),'white');ImageDraw.Draw(image).text((20,30),'A204 20260723',fill='black');engine.ocr(numpy.array(image));engine.close()
        report.update(status='PASS',ocr='PP-OCRv4 fast pass + selective metadata-cell recognition, local CPU');code=0
    except Exception:report.update(status='FAIL',error=traceback.format_exc());code=1
    (ROOT/'logs').mkdir(exist_ok=True);(ROOT/'logs/startup-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False,indent=2));return code
if __name__=='__main__':raise SystemExit(main())
