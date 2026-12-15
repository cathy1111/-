import contextlib,io,tempfile,unittest
from pathlib import Path
from argparse import Namespace
from unittest.mock import patch
import fitz
import split_experiments as app
from auto_continuations import inherit_continuations

class AutoContinuationTests(unittest.TestCase):
    def meta(self,i,title='加速性能试验记录表',car='A204',date='20260723',place='河北官厅'):
        return app.PageMeta(i,title,car,'',date,place,'','')
    def blank(self,i):return self.meta(i,'数据项','','','')
    def test_arbitrary_lengths_merge_in_order_and_stop_at_new_header(self):
        lengths=[1,3,5,6,8,20,25];metas=[];offset=0
        for n in lengths:
            metas.append(self.meta(offset));metas.extend(self.blank(i) for i in range(offset+1,offset+n));offset+=n
        inherit_continuations(metas);groups=app.group_contiguous(metas)
        self.assertEqual([len(pages) for _,pages in groups],lengths)
        for head,pages in groups:
            for i in pages:self.assertEqual(metas[i].continuation_head,head.page_index);self.assertEqual(metas[i].vehicle,'A204')
    def test_leading_empty_partial_and_page_gap_never_borrow_other_records(self):
        metas=[self.blank(0),self.meta(1),self.blank(2),self.meta(3,car=''),self.blank(4),self.meta(5),self.blank(7)]
        inherit_continuations(metas)
        self.assertEqual(metas[0].vehicle,'');self.assertEqual(metas[2].continuation_head,1)
        self.assertEqual(metas[4].vehicle,'');self.assertEqual(metas[7-1].vehicle,'')
    def test_preview_csv_roundtrip_keeps_page_membership(self):
        with tempfile.TemporaryDirectory() as tmp:
            metas=[self.meta(0),self.blank(1),self.blank(2),self.meta(3,car='E202')]
            inherit_continuations(metas);path=Path(tmp)/'preview.csv';app.write_preview_csv(metas,path,'V011')
            loaded=app.load_preview_csv(path);inherit_continuations(loaded)
            self.assertEqual([pages for _,pages in app.group_contiguous(loaded)],[[0,1,2],[3]])
            self.assertIn('自动续页',loaded[1].note)
    def test_one_command_exports_actual_pdf_without_confirmation_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(app,'active_outline',return_value=None),contextlib.redirect_stdout(io.StringIO()):
            root=Path(tmp);pdf=root/'original.pdf'
            with fitz.open() as source:
                for i in range(8):source.new_page().insert_text((40,40),'ORIGINAL-'+str(i+1))
                source.save(str(pdf))
            before=pdf.read_bytes();metas=[self.meta(0)]+[self.blank(i) for i in range(1,5)]+[self.meta(5,car='E202')]+[self.blank(i) for i in [6,7]]
            args=Namespace(input=str(pdf),out=str(root/'out'),version='V011',top_ratio=.4,max_pages=None,outline=None,rescan=False)
            with patch.object(app,'scan_pdf',return_value=metas):self.assertEqual(app.cmd_auto(args),0)
            exported=sorted((root/'out').rglob('*.pdf'));self.assertEqual(len(exported),2)
            counts=[]
            for path in exported:
                with fitz.open(str(path)) as result:counts.append(len(result))
            self.assertEqual(sorted(counts),[3,5]);self.assertEqual(pdf.read_bytes(),before)
            self.assertTrue(all('示例' not in path.name for path in exported))
    def test_example_provenance_remains_but_filename_has_no_example_prefix(self):
        self.assertEqual(app.outlines.prefix_filename('加速性能试验记录表-A204-20260723-河北官厅','1.3',True,True),'1.3-加速性能试验记录表-A204-20260723-河北官厅')
