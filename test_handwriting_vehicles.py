import unittest,tempfile,json,csv,contextlib,io,copy
from pathlib import Path
from unittest.mock import patch,Mock
from argparse import Namespace
import fitz
from PIL import Image
import split_experiments as app
from handwriting_retry import consensus,canonical,variants
from vehicle_merger import assign,family_of,cmd_vehicles

class HandwritingVehicleTests(unittest.TestCase):
 def test_date_formats_preserve_ambiguity_and_calendar_checks(self):
  for raw,want in [('２０２６年１１月１５日','20261115'),('2026—11—15','20261115'),('26/7/23','20260723'),('2026.7.20','20260720'),('2026723','20260723'),('2026115',''),('202611',''),('20260230',''),('2026年7月20号','20260720')]:self.assertEqual(app.normalized_date_value(raw),want,raw)
 def test_vehicle_format_does_not_invent_prefix(self):
  for raw,want in [('Ａ ２０５','A205'),('A－205号车','A205'),('A车205','A205'),('a205号','A205'),('205','205'),('R204','R204'),('A2O5','A2O5')]:self.assertEqual(app.parse_vehicle_value(raw),want,raw)
  self.assertEqual(family_of('205'),'');self.assertEqual(family_of('R204'),'');self.assertEqual(family_of('AB205'),'')
 def test_vehicle_only_accepts_clear_unlisted_ids_without_weakening_archive_roster(self):
  policy={'enabled':True,'vehicles':['A205'],'places':['西藏山南']}
  self.assertEqual(canonical('vehicle','A999',policy,family_ok=True),'A999')
  self.assertEqual(canonical('vehicle','A999',policy),'')
  self.assertEqual(canonical('vehicle','A2O5',policy),'A205')
  self.assertEqual(canonical('vehicle','R204',policy,family_ok=True),'')
 def test_standalone_labels_match_without_instrument_expiry(self):
  self.assertIsNotNone(app.DATE_LABEL.search('日期:20261115'));self.assertIsNotNone(app.PLACE_LABEL.search('地点西藏山南'));self.assertIsNotNone(app.VEHICLE_LABEL.search('样车编号A205'))
  self.assertIsNone(app.DATE_LABEL.search('仪器有效期20261115'));self.assertIsNone(app.DATE_LABEL.search('检定日期20261115'))
 def test_variant_conflicts_never_silently_choose_date(self):
  rows=[{'value':'20260720','source':'original','score':.99},{'value':'20260702','source':'gray-contrast','score':.95}]
  self.assertEqual(consensus(rows)[0],'')
  rows[1]['value']='20260720';self.assertEqual(consensus(rows)[0],'20260720')
 def test_gray_variants_keep_source_and_limit_upscale(self):
  image=Image.new('RGB',(100,60),'white');original=image.tobytes();items=list(variants(image));self.assertEqual([x[0] for x in items],['original','gray-contrast','upscale']);self.assertEqual(image.tobytes(),original);self.assertLessEqual(max(items[-1][1].size),3000)
 def meta(self,i,car='',blank=False):return app.PageMeta(i,'',car,'','','','','',vehicle_raw=car,quality_status='续页信息缺失' if blank else '待核对')
 def test_car_groups_preserve_order_and_stop_at_unknown_header(self):
  rows=[self.meta(0,'A201'),self.meta(1,blank=True),self.meta(2,'B205'),self.meta(3),self.meta(4,blank=True),self.meta(5,'A205'),self.meta(6,'F')]
  groups,maprows=assign(rows)
  self.assertEqual(groups['A'],[0,1,5]);self.assertEqual(groups['B'],[2]);self.assertEqual(groups['F'],[6]);self.assertEqual(groups['车号待核对'],[3,4]);self.assertEqual(maprows[1]['续页继承'],'是')
 def test_vehicle_only_exports_all_pages_without_dates_or_outline(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=root/'mixed.pdf'
   with fitz.open() as d:
    for i in range(7):d.new_page().insert_text((40,40),'ORIGINAL-'+str(i))
    d.save(pdf)
   before=pdf.read_bytes();rows=[self.meta(0,'A201'),self.meta(1,blank=True),self.meta(2,'B205'),self.meta(3),self.meta(4,blank=True),self.meta(5,'A205'),self.meta(6,'F')]
   args=Namespace(input=str(pdf),out=str(root/'work'),export_out=str(root/'cars'),max_pages=None)
   with patch.object(app,'scan_pdf',return_value=rows) as scan:self.assertEqual(cmd_vehicles(args),0);self.assertEqual(scan.call_args.kwargs['task_mode'],'vehicles')
   summary=json.loads((root/'work/vehicles-summary.json').read_text());folder=Path(summary['output']);self.assertEqual(summary['exported_pages'],7);self.assertEqual(summary['unknown_pages'],2)
   self.assertEqual({p.name for p in folder.glob('*.pdf')},{'A车.pdf','B车.pdf','F车.pdf','车号待核对.pdf'})
   with fitz.open(folder/'A车.pdf') as d:self.assertEqual(d.page_count,3);self.assertIn('ORIGINAL-0',d[0].get_text());self.assertIn('ORIGINAL-1',d[1].get_text());self.assertIn('ORIGINAL-5',d[2].get_text())
   self.assertEqual(pdf.read_bytes(),before)
 def test_permanent_progress_lock_does_not_abort_export(self):
  from live_export import LiveExporter
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=root/'source.pdf'
   with fitz.open() as d:d.new_page();d.save(pdf)
   from record_groups import atomic_json
   def locked(path,data):
    if Path(path).name=='live-export-status.json':raise PermissionError('test lock')
    return atomic_json(path,data)
   with patch('live_export.atomic_json',side_effect=locked):
    with LiveExporter(pdf,root/'work',root/'out','V011',None) as exporter:
     exporter.accept(app.PageMeta(0,'加速性能试验记录表','A205','','20261115','西藏山南','',''));exporter.finish()
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),1)
