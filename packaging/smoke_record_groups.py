"""Actual scanned 35-page grouping and 20-page whole-file preservation, offline."""
from argparse import Namespace
import json
from pathlib import Path
import shutil
import sys
import tkinter as tk
from unittest.mock import patch
app=Path(sys.argv[1]).resolve()
from demo_vehicle_data import generate_demo
from multipage_demo import generate
from split_experiments import get_ocr,cmd_import_outline
from record_group_window import RecordGroupWindow
import record_groups as rg

generate_demo(app/'examples/multi_vehicle')
for car in 'ABCDEF':cmd_import_outline(Namespace(input=str(app/'examples/multi_vehicle/full_outlines'/(car+'_outline.pdf')),out=str(app),vehicle=car))
whole,mixed=generate(app)
try:
    plan_path=rg.prepare(mixed,app/'out','mixed',reuse=False);plan=rg.load_plan(plan_path,mixed)
    assert [(g['start'],g['end']) for g in plan['groups']]==[(1,20),(21,35)],plan['groups']
    assert [g['vehicle'] for g in plan['groups']]==['A204','E202'],plan['groups']
    assert [g['time_code'] for g in plan['groups']]==['20260723','20260724'],plan['groups']
    assert not any(g['confirmed'] for g in plan['groups'])
    # Feed the actual scanned OCR results through the simple one-command workflow, no group window or approvals.
    import split_experiments as core
    from argparse import Namespace
    raw=[core.PageMeta(**plan['page_metadata'][str(i)]) for i in range(1,36)]
    automatic=app/'out/automatic'
    args=Namespace(input=str(mixed),out=str(automatic),version='V011',top_ratio=.4,max_pages=None,outline=None,rescan=False)
    with patch.object(core,'scan_pdf',return_value=raw):assert core.cmd_auto(args)==0
    auto_files=list(automatic.rglob('*.pdf'));assert len(auto_files)==2,auto_files
    import fitz
    sizes=[]
    for file in auto_files:
        assert not file.name.startswith('示例-')
        with fitz.open(str(file)) as doc:sizes.append(len(doc))
    assert sorted(sizes)==[15,20],sizes
    print('AUTOMATIC_CONTINUATIONS_SCANNED_20_15_NO_APPROVAL: PASS',flush=True)
    # Real scanned sample must export without individual approvals, even if directory rename is denied.
    with patch.object(Path,'rename',side_effect=PermissionError(5,'simulated directory rename denied')):
        fast_folder,fast_rows=rg.export_plan(mixed,plan,app/'out/fast-mode',require_confirmation=False)
    assert [r['页数'] for r in fast_rows]==[20,15]
    assert all(r['人工确认']=='否' for r in fast_rows)
    assert json.loads((fast_folder/'导出状态.json').read_text(encoding='utf-8'))['status']=='complete'
    errors=[];root=tk.Tk();root.withdraw();root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    ui=RecordGroupWindow(root);ui.set_pdf(mixed);ui.load_project(plan_path);root.update()
    with patch('record_group_window.messagebox.showwarning',side_effect=lambda *a:errors.append(str(a))),patch('record_group_window.messagebox.showerror',side_effect=lambda *a:errors.append(str(a))):
        for group in list(ui.plan['groups']):ui.tree.selection_set(group['id']);ui.selected();ui.confirm();root.update()
    assert not errors,errors
    assert all(g['confirmed'] for g in ui.plan['groups']),ui.plan['groups'];plan=ui.plan;root.destroy()
    folder,rows=rg.export_plan(mixed,plan,plan_path.parent)
    assert [r['页数'] for r in rows]==[20,15]
    assert [r['车辆文件夹'] for r in rows]==['A车','E车']
    assert (folder/'A车').is_dir() and (folder/'E车').is_dir()
    assert all(not r['文件名'].startswith('示例-') and r['是否示例']=='是' for r in rows)
    import fitz
    with fitz.open(str(mixed)) as original:
        for row in rows:
            with fitz.open(str(folder/row['相对路径'])) as part:
                assert len(part)==row['页数']
                for index in [0,len(part)-1]:
                    a=part[index].get_pixmap();b=original[row['起始页']-1+index].get_pixmap();assert a.samples==b.samples
    path=rg.prepare(whole,app/'out','whole',reuse=False);single=rg.load_plan(path,whole)
    assert len(single['page_metadata'])==1
    rg.confirm_group(single,0);folder,rows=rg.export_plan(whole,single,path.parent)
    assert rows[0]['页数']==20
    assert (folder/rows[0]['相对路径']).read_bytes()==whole.read_bytes()
    report={'status':'PASS','actual_scanned_mixed_pages':35,'exported_page_counts':[20,15],'whole_pdf_pages':20,'whole_mode_ocr_pages':1,
        'vehicle_subfolders':'A车/E车 checked','gui_confirmation':'PASS','page_order_and_original_preservation':'PASS','network':'Python and OCR engine outbound blocked','win10_real_machine_test':'NOT PERFORMED'}
    (app/'MULTIPAGE_TEST_REPORT.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print('MULTIPAGE_SCANNED_OCR_AND_GUI='+json.dumps(report),flush=True)
finally:get_ocr().close()
for name in ['out','outlines','logs','examples/multi_vehicle']:
    if (app/name).exists():shutil.rmtree(app/name)
