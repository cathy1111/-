import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import fitz
import record_groups as rg
import split_experiments as app

class GroupTests(unittest.TestCase):
    def setUp(self):self.catalog=patch.object(app,'active_outline',return_value=None);self.catalog.start()
    def tearDown(self):self.catalog.stop()
    def pdf(self,root,pages=35):
        path=root/'source.pdf'
        with fitz.open() as doc:
            for index in range(pages):doc.new_page(width=200,height=280).insert_text((20,40),'DATA-'+str(index+1))
            doc.save(str(path))
        return path
    def meta(self,index,title='加速性能试验记录表',vehicle='A204',date='20260723',place='河北官厅'):
        return app.PageMeta(index,title,vehicle,'',date,place,'','')
    def plan(self,pdf,metas,mode='mixed'):
        source=app.pdf_identity(pdf)
        return {'schema':1,'mode':mode,'source':source,'pdf_path':str(pdf),'catalog_signature':rg.catalog_signature(None),
            'page_metadata':{str(m.page_index+1):rg.asdict(m) for m in metas},'groups':rg.suggest(metas,source['pages'])}
    def approve(self,plan):
        for i in range(len(plan['groups'])):rg.confirm_group(plan,i)
    def test_whole_pdf_reads_only_home_page_and_preserves_all_twenty_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,20);before=pdf.read_bytes()
            with patch.object(app,'scan_pdf',return_value=[self.meta(0)]) as scanned,contextlib.redirect_stdout(io.StringIO()):path=rg.prepare(pdf,root/'out','whole')
            self.assertEqual(scanned.call_args.kwargs['max_pages'],1)
            plan=rg.load_plan(path,pdf);self.assertEqual([(g['start'],g['end']) for g in plan['groups']],[(1,20)])
            self.assertFalse(plan['groups'][0]['confirmed'])
            with self.assertRaisesRegex(ValueError,'尚未人工确认'):rg.export_plan(pdf,plan,path.parent)
            self.approve(plan)
            with contextlib.redirect_stdout(io.StringIO()):folder,rows=rg.export_plan(pdf,plan,path.parent)
            self.assertEqual(rows[0]['页数'],20);self.assertEqual((folder/rows[0]['相对路径']).read_bytes(),before);self.assertEqual(pdf.read_bytes(),before)
    def test_twenty_plus_fifteen_export_counts_order_and_home_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root);plan=self.plan(pdf,[self.meta(0),self.meta(20,'外部尺寸与几何特性参数测定记录表','E202')]);self.approve(plan)
            with contextlib.redirect_stdout(io.StringIO()):folder,rows=rg.export_plan(pdf,plan,root/'out')
            self.assertEqual([r['页数'] for r in rows],[20,15]);self.assertEqual([r['车号'] for r in rows],['A204','E202'])
            for row,first,last in zip(rows,[1,21],[20,35]):
                with fitz.open(str(folder/row['相对路径'])) as doc:
                    self.assertEqual(len(doc),last-first+1);self.assertIn('DATA-'+str(first),doc[0].get_text());self.assertIn('DATA-'+str(last),doc[-1].get_text())
            self.assertTrue((folder/'分组导出清单.csv').is_file())
    def test_manual_boundary_does_not_copy_previous_car_and_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root);plan=self.plan(pdf,[self.meta(0)])
            self.assertEqual(len(plan['groups']),1);rg.split_at(plan,21);new=plan['groups'][1]
            self.assertEqual(new['vehicle'],'');self.assertEqual(new['time_code'],'');self.assertFalse(new['confirmed'])
            with self.assertRaisesRegex(ValueError,'补齐'):rg.confirm_group(plan,1)
            new.update(experiment='装备质量质心测定记录表',vehicle='E202',time_code='20260724',place='北京试验场');self.approve(plan)
            self.assertEqual(plan['groups'][1]['place'],'北京试验场');self.assertEqual(rg.validate_ranges(plan)[0]['end'],20)
    def test_repeated_headers_do_not_split_every_continuation_page(self):
        groups=rg.suggest([self.meta(i) for i in range(20)],20);self.assertEqual([(g['start'],g['end']) for g in groups],[(1,20)])
    def test_coverage_overlap_gap_and_out_of_range_block_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf=self.pdf(Path(tmp));plan=self.plan(pdf,[self.meta(0),self.meta(20,'装备质量质心测定记录表')]);self.approve(plan)
            for end in [19,21,36]:
                changed=copy.deepcopy(plan);changed['groups'][0]['end']=end
                with self.assertRaises(ValueError):rg.validate_ranges(changed)
            changed=copy.deepcopy(plan);changed['groups'][-1]['end']=34
            with self.assertRaisesRegex(ValueError,'末尾'):rg.validate_ranges(changed)
    def test_source_change_blocks_saved_group_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,20);plan=self.plan(pdf,[self.meta(0)]);self.approve(plan)
            pdf.write_bytes(pdf.read_bytes()+b'\nchanged')
            with self.assertRaisesRegex(ValueError,'原PDF内容已改变'):rg.export_plan(pdf,plan,root/'out')
    def test_changing_start_requires_reloading_home_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf=self.pdf(Path(tmp));plan=self.plan(pdf,[self.meta(0)]);plan['groups'][0]['start']=2
            with self.assertRaises(ValueError):rg.confirm_group(plan,0)
    def test_merge_invalidates_confirmation_and_preserves_first_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf=self.pdf(Path(tmp));plan=self.plan(pdf,[self.meta(0),self.meta(20,'装备质量质心测定记录表','E202')]);self.approve(plan);rg.merge_next(plan,0)
            self.assertEqual(len(plan['groups']),1);self.assertFalse(plan['groups'][0]['confirmed']);self.assertEqual(plan['groups'][0]['vehicle'],'A204');self.assertEqual(plan['groups'][0]['end'],35)
    def test_saved_drafts_resume_without_repeating_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,20)
            with patch.object(app,'scan_pdf',return_value=[self.meta(0)]),contextlib.redirect_stdout(io.StringIO()):path=rg.prepare(pdf,root/'out','whole')
            plan=rg.load_plan(path);self.approve(plan);rg.atomic_json(path,plan)
            with patch.object(app,'scan_pdf',side_effect=AssertionError('should reuse draft')),contextlib.redirect_stdout(io.StringIO()):again=rg.prepare(pdf,root/'out','whole')
            self.assertTrue(rg.load_plan(again)['groups'][0]['confirmed'])
    def test_partial_repeated_header_does_not_erase_boundary_evidence(self):
        groups=rg.suggest([self.meta(0),self.meta(5,vehicle='',date='',place='河北官厅'),self.meta(20,vehicle='E202',date='20260724')],35)
        self.assertEqual([(g['start'],g['end']) for g in groups],[(1,20),(21,35)])
    def test_outline_change_cancels_confirmations_and_recomputes_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,20);csv=root/'outline.csv'
            csv.write_text('大纲序号,科目名称,示例标记\n1.3,加速性能试验记录表,示例\n',encoding='utf-8-sig')
            example=app.outlines.read_source(csv)[0]
            with patch.object(app,'active_outline',return_value=example):
                plan=self.plan(pdf,[self.meta(0)]);plan['catalog_signature']=rg.catalog_signature(example);self.approve(plan)
                self.assertTrue(plan['groups'][0]['example']);self.assertFalse(plan['groups'][0]['filename'].startswith('示例'))
            csv.write_text('大纲序号,科目名称\n9.1,加速性能试验记录表\n',encoding='utf-8-sig');real=app.outlines.read_source(csv)[0]
            with patch.object(app,'active_outline',return_value=real):
                self.assertTrue(rg.refresh_catalog(plan));self.assertFalse(plan['groups'][0]['confirmed']);self.approve(plan)
                self.assertTrue(plan['groups'][0]['filename'].startswith('9.1-'))
    def test_interrupted_regeneration_cannot_reuse_old_confirmed_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,20)
            with patch.object(app,'scan_pdf',return_value=[self.meta(0)]),contextlib.redirect_stdout(io.StringIO()):path=rg.prepare(pdf,root/'out','whole')
            plan=rg.load_plan(path);self.approve(plan);rg.atomic_json(path,plan)
            with patch.object(app,'scan_pdf',side_effect=InterruptedError('paused')),contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(InterruptedError):rg.prepare(pdf,root/'out','whole',reuse=False)
            with self.assertRaisesRegex(ValueError,'尚未完成'):rg.load_plan(path)
            with patch.object(app,'scan_pdf',return_value=[self.meta(0)]) as scan,contextlib.redirect_stdout(io.StringIO()):rg.prepare(pdf,root/'out','whole')
            self.assertEqual(scan.call_count,1);self.assertFalse(rg.load_plan(path)['groups'][0]['confirmed'])
    def test_failed_export_removes_partial_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,20);plan=self.plan(pdf,[self.meta(0)]);self.approve(plan)
            with patch.object(rg.shutil,'copyfile',side_effect=OSError('disk full')):
                with self.assertRaisesRegex(OSError,'disk full'):rg.export_plan(pdf,plan,root/'out')
            self.assertFalse(list((root/'out').glob('_未完成_*')));self.assertTrue(pdf.is_file())
if __name__=='__main__':unittest.main()
