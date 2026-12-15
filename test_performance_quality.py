import unittest,tempfile,json,copy
from pathlib import Path
from io import BytesIO
from PIL import Image
import fitz
from page_reuse import plan
from parallel_scan import choose_budget
import outline_catalog as oc
from vehicle_outlines import VehicleBank
from subject_aliases import put,match
from output_quality import verify
from scan_checkpoint import hash_file

class PerformanceQualityTests(unittest.TestCase):
 def raster(self):
  b=BytesIO();Image.new('RGB',(80,100),'white').save(b,format='PNG');return b.getvalue()
 def test_exact_shared_inputs_need_no_rendering(self):
  with fitz.open() as d:
   p=d.new_page(width=80,height=100);p.insert_image(p.rect,stream=self.raster());d.copy_page(0);d.copy_page(0)
   stats={};self.assertEqual(plan(d,3,stats=stats),[0,0,0]);self.assertEqual(stats['pages_rendered_for_reuse'],0);self.assertEqual(stats['exact_input_reuse'],2)
 def test_different_reference_but_same_pixels_uses_pixel_proof(self):
  with fitz.open() as d:
   for _ in range(2):p=d.new_page(width=80,height=100);p.insert_image(p.rect,stream=self.raster())
   stats={};self.assertEqual(plan(d,2,stats=stats),[0,0]);self.assertGreater(stats['pages_rendered_for_reuse'],0)
 def test_changed_content_and_crop_never_reuse_other_page(self):
  with fitz.open() as d:
   p=d.new_page(width=80,height=100);p.insert_image(p.rect,stream=self.raster());d.fullcopy_page(0)
   d[1].insert_text((5,20),'A205');d.fullcopy_page(0);d[2].set_cropbox(fitz.Rect(0,0,60,90))
   self.assertEqual(plan(d,3),[0,1,2])
 def test_four_workers_for_36_images_only_when_resources_suffice(self):
  gb=1024**3
  self.assertEqual(choose_budget(36,8,8*gb,{})['workers'],4)
  self.assertEqual(choose_budget(36,4,4*gb,{})['workers'],2)
  self.assertEqual(choose_budget(36,8,2*gb,{})['workers'],1)
 def bank(self,root):
  folder=root/'outlines';folder.mkdir()
  for car in ['A','C']:oc.write_catalog(oc.Catalog([oc.make_entry('3.2','装备质量质心测定'),oc.make_entry('3.3','加速性能试验')],folder/('vehicle_'+car+'.csv')),folder/('vehicle_'+car+'.csv'))
  return VehicleBank.load(folder)
 def test_alias_scoped_to_vehicle_and_existing_number(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);bank=self.bank(root);put(root,bank,'C','配重明细表','3.2')
   cat=bank.select('C203')[1]
   self.assertEqual(match(root,'C203','配重明细表',cat).number,'3.2')
   self.assertIsNone(match(root,'A204','配重明细表',bank.select('A204')[1]))
   with self.assertRaises(ValueError):put(root,bank,'C','某表','9.9')
 def test_outline_replacement_invalidates_alias(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);bank=self.bank(root);put(root,bank,'C','配重明细表','3.2');cat=bank.select('C203')[1]
   with cat.path.open('a',encoding='utf-8') as f:f.write('\n')
   self.assertEqual(match(root,'C203','配重明细表',cat).number,'')
 def test_full_car_alias_overrides_family_without_crossing_vehicles(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);bank=self.bank(root);put(root,bank,'C','配重明细表','3.2');put(root,bank,'C203','配重明细表','3.3');cat=bank.select('C203')[1]
   self.assertEqual(match(root,'C203','配重明细表',cat).number,'3.3');self.assertEqual(match(root,'C204','配重明细表',cat).number,'3.2')
 def group(self,path,pages):return dict(path=str(path),pages=pages,sha256=hash_file(path),experiment='配重明细表',vehicle='C203',time_code='20260723',location_raw='河北官厅',outline_active=True,outline_no='',outline_example=False)
 def pdf(self,path):
  with fitz.open() as d:d.new_page();d.save(path)
 def test_audit_reports_missing_number_without_claiming_ocr_correctness(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p=root/'one.pdf';self.pdf(p);report=verify(root,[self.group(p,[0])],1,1)
   self.assertEqual(report['structure_status'],'PASS');self.assertEqual(report['unmatched_subjects'],1);self.assertEqual(report['naming_exception_files'],1)
   self.assertTrue((root/'output-audit.csv').exists());self.assertTrue((root/'unmatched-subjects.csv').exists())
 def test_audit_rejects_duplicate_missing_and_corrupt_exports(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p=root/'one.pdf';self.pdf(p);g=self.group(p,[0])
   with self.assertRaises(ValueError):verify(root,[g,g],2,2)
   with self.assertRaises(ValueError):verify(root,[g],2,2)
   p.write_bytes(b'broken')
   with self.assertRaises(Exception):verify(root,[g],1,1)
 def test_changed_alias_blocks_old_preview_export(self):
  import split_experiments as app
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);bank=self.bank(root);work=root/'work';work.mkdir();app.write_outline_identity(work,bank)
   put(root,bank,'C','配重明细表','3.2')
   with self.assertRaises(ValueError):app.verify_outline_identity(work,[])
