"""Functional checks on a modern Windows runner; explicitly NOT a Win7 OS certification."""
import argparse
import csv
import json
import shutil
import sys
from pathlib import Path
app=Path(sys.argv[1]).resolve()
assert Path(sys.prefix).resolve()==app/'runtime'
assert sys.version_info[:2]==(3,10)
import fitz,numpy,PIL,tkinter
import batch_constraints as constraints
policy=constraints.load();assert policy['enabled'] and len(policy['vehicles'])==36 and len(policy['places'])==7
assert constraints.vehicle('R204',policy)[0]=='' and constraints.vehicle('A04',policy)[0]=='A204'
assert constraints.place('南昌',policy)[0]=='南昌' and constraints.place('巴彦淖尔',policy)[0]=='巴彦淖尔'
print('BUNDLED_CANDIDATE_POLICY_36_CARS_7_PLACES: PASS',flush=True)
for module in [fitz,numpy,PIL]:assert str(Path(module.__file__).resolve()).startswith(str(app/'runtime'))
from desktop_app import DesktopApp
from outline_manager import OutlineManager
for factory in [DesktopApp,OutlineManager]:
    root=tkinter.Tk();root.withdraw();factory(root);root.update_idletasks();root.destroy()
from split_experiments import get_ocr,cmd_import_outline,cmd_preview,cmd_split
from demo_vehicle_data import generate_demo
folder=app/'examples/multi_vehicle';generate_demo(folder)
for car in 'ABCDEF':cmd_import_outline(argparse.Namespace(input=str(folder/'full_outlines'/(car+'_outline.pdf')),out=str(app),vehicle=car))
args=argparse.Namespace(input=str(folder/'mixed_vehicle_records_scan.pdf'),out=str(app/'out'),version='V011',top_ratio=.4,max_pages=None,outline=None,rescan=False)
try:
    cmd_preview(args)
    with (app/'out/preview.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
    assert [r['车号'] for r in rows]==['A204','B201','C201','D201','E202','F201'],rows
    assert [r['大纲序号'] for r in rows]==[f'{n}.3' for n in range(1,7)],rows
    assert all(r['时间码']=='20260723' and r['试验地点']=='河北官厅' for r in rows),rows
    cmd_split(args);assert len(list((app/'out').rglob('*.pdf')))==6
    assert {p.parent.name for p in (app/'out').rglob('*.pdf')}=={car+'车' for car in 'ABCDEF'}
finally:get_ocr().close()
report={'result':'PASS','python':sys.version,'pdf':fitz.VersionBind,'ocr':'PP-OCRv4 + selective PP-OCRv5 metadata cells','gui':'PASS','scanned_pages':6,
    'outbound':'Python and OCR executables blocked by Windows Firewall','windows10_real_machine_test':'NOT PERFORMED','status':'compatibility trial'}
(app/'BUILD_TEST_REPORT.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print('WIN10_BUILD_SMOKE_REPORT='+json.dumps(report,ensure_ascii=False),flush=True)
for name in ['out','outlines','logs','examples','__pycache__']:
    if (app/name).exists():shutil.rmtree(app/name)
for name in ['outline_manager_state.json','.outline_manager.lock','desktop_state.json','.desktop_app.lock']:
    p=app/name
    if p.exists():p.unlink()
