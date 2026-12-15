import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
import batch_constraints as bc
import split_experiments as app
from auto_continuations import inherit_continuations

class ConstraintTests(unittest.TestCase):
    def setUp(self):self.p=bc.validate(json.loads((Path(__file__).parent/'batch_constraints.defaults.json').read_text()))
    def test_all_36_vehicles_including_a205_and_seven_places(self):
        self.assertEqual(len(self.p['vehicles']),36)
        for car in ['A201','A205','F206']:self.assertEqual(bc.vehicle(car,self.p)[0],car)
        self.assertEqual(len(self.p['places']),7)
        for place in ['南昌','巴彦淖尔','包头447靶场','包头617后山']:self.assertEqual(bc.place(place,self.p)[0],place)
    def test_unique_corrections_and_ambiguous_prefixes(self):
        for raw,expected in [('A04','A204'),('E222','E202'),('4204','A204'),('A2O4','A204')]:self.assertEqual(bc.vehicle(raw,self.p)[0],expected)
        for raw in ['R204','3204','204','G204']:
            result,note,candidates=bc.vehicle(raw,self.p);self.assertEqual(result,'');self.assertIn('待核对',note)
    def test_site_numbers_and_short_names_not_guessed(self):
        self.assertEqual(bc.place('包头447靶埸',self.p)[0],'包头447靶场')
        self.assertEqual(bc.place('河北宫厅',self.p)[0],'河北官厅')
        self.assertEqual(bc.place('湖北省襄阳市',self.p)[0],'湖北襄阳')
        self.assertEqual(bc.place('南昌市',self.p)[0],'南昌')
        from location_catalog import resolve,load
        self.assertEqual(resolve('河水·定厅',load())[0],'河北官厅')
        self.assertEqual(resolve('河北·官厅',load())[0],'河北官厅')
        for raw in ['包头617靶场','南冒','佰业E厅','业安万']:self.assertEqual(bc.place(raw,self.p)[0],'')
    def test_date_range_optional_and_never_invents_date(self):
        self.assertEqual(bc.date('20260702',self.p)[0],'20260702')
        self.p.update(date_min='20260720',date_max='20260731')
        self.assertEqual(bc.date('20260702',self.p)[0],'');self.assertEqual(bc.date('20260723',self.p)[0],'20260723')
        self.assertEqual(bc.date('',self.p)[0],'')
    def test_invalid_range_rejected(self):
        for a,b in [('20260230',''),('20260731','20260720')]:
            bad=copy.deepcopy(self.p);bad.update(date_min=a,date_max=b)
            with self.assertRaises(ValueError):bc.validate(bad)
    def test_raw_fields_kept_and_rejected_header_not_borrowed(self):
        head=app.PageMeta(0,'试验记录表','A204','','20260723','河北官厅','','',vehicle_raw='A204',location_ocr_raw='河北官厅')
        bad=app.PageMeta(1,'另一试验记录表','R204','','20260723','佰业E厅','','',vehicle_raw='R204',location_ocr_raw='佰业E厅')
        blank=app.PageMeta(2,'数据项','','','','','','')
        for meta in [head,bad,blank]:bc.assess(meta,self.p)
        inherit_continuations([head,bad,blank])
        self.assertEqual(bad.vehicle_raw,'R204');self.assertEqual(bad.vehicle,'');self.assertEqual(bad.quality_status,'待核对')
        self.assertEqual(blank.vehicle,'')
    def test_genuine_empty_continuations_still_inherit(self):
        head=app.PageMeta(0,'试验记录表','A204','','20260723','河北官厅','','')
        blank=app.PageMeta(1,'数据项','','','','','','')
        for m in [head,blank]:bc.assess(m,self.p)
        inherit_continuations([head,blank]);self.assertEqual(blank.vehicle,'A204');self.assertEqual(blank.quality_status,head.quality_status)
    def test_policy_change_blocks_stale_preview(self):
        import fitz
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=root/'source.pdf';policy=root/'batch_constraints.json'
            with fitz.open() as d:d.new_page();d.save(str(pdf))
            policy.write_text(json.dumps(self.p),encoding='utf-8')
            with patch.object(bc,'ROOT',root):
                app.write_preview_identity(pdf,root);self.assertEqual(app.verify_preview_identity(pdf,root),1)
                self.p['places'].append('新试验场');policy.write_text(json.dumps(self.p),encoding='utf-8')
                with self.assertRaisesRegex(ValueError,'候选范围'):app.verify_preview_identity(pdf,root)
    def test_date_cell_has_recognition_only_retry(self):
        import fitz
        engine=Mock();engine.ocr.return_value=[[('2026年7月23日',.96)]]
        with fitz.open() as d:
            page=d.new_page();anchor=[app.OCRBox(10,50,80,70,'试验时间',.99)]
            with patch.object(app,'ocr_boxes',return_value=[]),patch.object(app,'_OCR',engine),patch.object(app,'get_ocr',return_value=engine):
                value=app.retry_labelled_field(page,anchor,app.DATE_LABEL,app.normalized_date_value,None,0,'date')
            self.assertEqual(value,'20260723');self.assertFalse(engine.ocr.call_args.kwargs['det'])

    def test_rejected_fields_export_to_pending_without_changing_original_ocr(self):
        import fitz
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=root/'source.pdf'
            with fitz.open() as d:d.new_page();d.save(str(pdf))
            meta=app.PageMeta(0,'试验记录表','R204','','20260723','未知场地','','',vehicle_raw='R204',location_ocr_raw='未知场地')
            bc.assess(meta,self.p);paths=app.split_pdf(pdf,[meta],root/'out','V011')
            self.assertEqual(len(paths),1);self.assertIn('待核对',paths[0].parts);self.assertNotIn('R204',paths[0].name)
            self.assertEqual(meta.vehicle_raw,'R204')
    def test_split_date_fragments_recognized_inside_bounded_cell(self):
        import fitz
        engine=Mock();engine.ocr.return_value=[[('202',.96),('6年7月23日',.97)]]
        with fitz.open() as d:
            page=d.new_page();anchor=[app.OCRBox(10,50,80,70,'试验时间',.99)]
            with patch.object(app,'ocr_boxes',return_value=[]),patch.object(app,'_OCR',engine),patch.object(app,'get_ocr',return_value=engine):
                value=app.retry_labelled_field(page,anchor,app.DATE_LABEL,app.normalized_date_value,None,0,'date')
            self.assertEqual(value,'20260723')
    def test_image_identity_survives_extraction_and_rejects_overlay(self):
        from PIL import Image
        import io,fitz
        stream=io.BytesIO();Image.new('RGB',(80,100),'white').save(stream,format='JPEG')
        with fitz.open() as d:
            page=d.new_page(width=80,height=100);page.insert_image(page.rect,stream=stream.getvalue());identity=app.page_image_fingerprint(page)
            with fitz.open() as copy:
                copy.insert_pdf(d);self.assertEqual(app.page_image_fingerprint(copy[0]),identity)
            page.draw_line((0,0),(20,20));self.assertIsNone(app.page_image_fingerprint(page))
