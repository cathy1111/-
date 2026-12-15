import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
try:
    import cv2
except ModuleNotFoundError:
    raise unittest.SkipTest('Selective OpenCV cell reader belongs to the Windows10 payload')
import numpy as np,fitz
import split_experiments as app
import batch_constraints as bc
from selective_ocr import decide,map_place
from field_cell_reader import grids,value_cell,deskew

class SelectiveUpdateTests(unittest.TestCase):
    def setUp(self):self.p=bc.validate(json.loads((Path(__file__).parent/'batch_constraints.defaults.json').read_text()))
    def test_cell_boundaries_follow_grid_when_table_moves(self):
        for dx in [0,50]:
            image=np.full((200,600,3),255,np.uint8)
            for x in [10+dx,100+dx,300+dx,400+dx]:cv2.line(image,(x,20),(x,180),(0,0,0),2)
            for y in [20,80,140,180]:cv2.line(image,(10+dx,y),(400+dx,y),(0,0,0),2)
            h,v=grids(image);cell=value_cell(image,(30+dx,35,80+dx,60),h,v)
            self.assertIsNotNone(cell);self.assertAlmostEqual(cell[2][0],103+dx,delta=2);self.assertAlmostEqual(cell[2][2],297+dx,delta=2)
    def test_missing_grid_does_not_invent_cell(self):
        image=np.full((200,500,3),255,np.uint8);h,v=grids(image)
        self.assertIsNone(value_cell(image,(10,20,100,40),h,v))
    def test_shape_matching_needs_unique_close_place_and_same_site_digits(self):
        for text in ['河北宜斤','河北官万','河北空厅']:self.assertEqual(map_place(text,self.p)[0],'河北官厅')
        for text in ['河北新城','包头617靶场','南冒']:self.assertEqual(map_place(text,self.p)[0],'')
    def test_conflicting_fine_dates_not_guessed(self):
        observations=[{'text':'2026年7月2日','score':.98,'source':'cell-raw'},{'text':'2026年7月20日','score':.97,'source':'cell-clean'}]
        self.assertEqual(decide('date',observations,self.p)[0],'')
    def test_cell_date_not_truncated_by_other_fast_reading(self):
        observations=[{'text':'2026年7月2日','score':.7,'source':'fast'},{'text':'2026年7月20日','score':.96,'source':'cell-raw'}]
        self.assertEqual(decide('date',observations,self.p)[0],'20260720')
    def test_vehicle_conflict_requires_cross_reading_evidence(self):
        observations=[{'text':'E202','score':.9,'source':'fast'},{'text':'F202','score':.77,'source':'cell-raw'},{'text':'E202','score':.8,'source':'cell-clean'}]
        self.assertEqual(decide('vehicle',observations,self.p)[0],'E202')
        self.assertEqual(decide('vehicle',observations[1:],self.p)[0],'')
    def test_reader_entry_bypasses_page_answer_rules(self):
        meta=app.PageMeta(0,'试验记录表','A204','','20260723','河北官厅','','');engine=Mock();engine.read_metadata.return_value=meta
        with fitz.open() as d:
            page=d.new_page()
            with patch('pathlib.Path.is_file',return_value=True),patch.object(app,'get_ocr',return_value=engine),patch.object(app,'apply_confirmed_rules',side_effect=AssertionError('page answers must not be used')):
                self.assertIs(app.scan_one_page(page,0,.4,None,[],{}),meta)
    def test_export_directory_contains_only_pdfs(self):
        from argparse import Namespace
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=root/'source.pdf'
            with fitz.open() as d:
                for _ in range(2):d.new_page()
                d.save(str(pdf))
            metas=[app.PageMeta(0,'试验记录表','A204','','20260723','河北官厅','',''),app.PageMeta(1,'数据项','','','','','','')]
            args=Namespace(input=str(pdf),out=str(root/'work/current'),export_out=str(root/'results'),version='V011',top_ratio=.4,max_pages=None,outline=None,rescan=False)
            with patch.object(app,'scan_pdf',return_value=metas),patch.object(app,'active_outline',return_value=None):self.assertEqual(app.cmd_auto(args),0)
            self.assertEqual(len(list((root/'results').rglob('*.pdf'))),1)
            self.assertTrue((root/'work/current/preview.csv').is_file())
            self.assertFalse(any(p.suffix in ['.json','.csv','.lock'] for p in (root/'results').rglob('*')))

class BlankOptimizationTests(unittest.TestCase):
    def engine(self):
        from selective_ocr import SelectiveOCR
        from types import SimpleNamespace
        engine=SelectiveOCR.__new__(SelectiveOCR);engine.spec={};engine.base=Mock(return_value=SimpleNamespace(txts=[]));engine.base.text_det.limit_side_len=736;return engine
    def test_only_truly_white_page_skips_ocr(self):
        from PIL import Image
        from io import BytesIO
        image=BytesIO();Image.new('RGB',(160,220),'white').save(image,format='PNG')
        with fitz.open() as doc:
            page=doc.new_page(width=160,height=220);page.insert_image(page.rect,stream=image.getvalue());engine=self.engine();meta=engine.read_metadata(page,0)
            self.assertEqual(meta.experiment,'未知');self.assertEqual(meta.vehicle,'');engine.base.assert_not_called()
    def test_visible_text_overlay_is_not_treated_as_empty_image(self):
        from PIL import Image
        from io import BytesIO
        image=BytesIO();Image.new('RGB',(160,220),'white').save(image,format='PNG')
        with fitz.open() as doc:
            page=doc.new_page(width=160,height=220);page.insert_image(page.rect,stream=image.getvalue());page.insert_text((10,25),'A205')
            engine=self.engine();engine.read_metadata(page,0);self.assertTrue(engine.base.called)
