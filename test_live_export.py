import unittest,tempfile,copy,contextlib,io
from pathlib import Path
from unittest.mock import patch
from argparse import Namespace
import fitz
import split_experiments as app
from live_export import LiveExporter

class LiveExportTests(unittest.TestCase):
 def meta(self,i,blank=False,car='A204'):
  return app.PageMeta(i,'数据项' if blank else '加速性能试验记录表','' if blank else car,'','' if blank else '20260723','' if blank else '河北官厅','','')
 def source(self,root,count=8):
  path=root/'source.pdf'
  with fitz.open() as d:
   for i in range(count):d.new_page().insert_text((40,40),'ORIGINAL-'+str(i+1))
   d.save(path)
  return path
 def exporter(self,pdf,root):return LiveExporter(pdf,root/'work',root/'out','V011',None)
 def test_exports_before_end_and_waits_for_continuation_boundary(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root);original=pdf.read_bytes()
   with self.exporter(pdf,root) as e:
    e.accept(self.meta(0));e.accept(self.meta(1,True));e.accept(self.meta(2,True))
    self.assertEqual(list((root/'out').rglob('*.pdf')),[])
    e.accept(self.meta(3,car='E202'))
    files=list((root/'out').rglob('*.pdf'));self.assertEqual(len(files),1)
    with fitz.open(files[0]) as d:self.assertEqual(d.page_count,3);self.assertIn('ORIGINAL-3',d[2].get_text())
    e.accept(self.meta(4,True));e.finish()
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),2);self.assertEqual(original,pdf.read_bytes())
 def test_pause_preserves_closed_groups_resume_has_no_duplicates(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root);rows=[self.meta(0),self.meta(1,True),self.meta(2,car='E202'),self.meta(3,True)]
   with self.assertRaises(InterruptedError):
    with self.exporter(pdf,root) as e:
     for row in rows:e.accept(row)
     raise InterruptedError('pause')
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),1)
   with self.exporter(pdf,root) as e:
    for row in rows:e.accept(row)
    e.finish();self.assertEqual(len(e.paths),2)
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),2)
 def test_repeated_complete_headers_stay_distinct(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root)
   with self.exporter(pdf,root) as e:
    for i in range(8):e.accept(self.meta(i))
    self.assertEqual(len(list((root/'out').rglob('*.pdf'))),7)
    e.finish()
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),8)
 def test_replay_callback_is_ignored_and_raw_rows_not_mutated(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root);rows=[self.meta(0),self.meta(1,True),self.meta(2,car='E202')];before=copy.deepcopy(rows)
   with self.exporter(pdf,root) as e:
    for row in rows:e.accept(row)
    for row in rows:e.accept(row)
    e.finish()
   self.assertEqual(rows,before);self.assertEqual(len(list((root/'out').rglob('*.pdf'))),2)
 def test_atomic_write_crash_after_pdf_commit_recovers_without_duplicate(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root)
   with self.assertRaises(OSError):
    with self.exporter(pdf,root) as e:
     e.accept(self.meta(0))
     # Intent is durable before PDF write; fail the final file hash/ledger commit.
     from scan_checkpoint import hash_file
     def fail_output(path):
      if Path(path).parent.name=='A车':raise OSError('simulated crash')
      return hash_file(path)
     with patch('live_export.hash_file',side_effect=fail_output):e.finish()
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),1)
   with self.exporter(pdf,root) as e:e.accept(self.meta(0));e.finish()
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),1)
 def test_user_changed_export_is_preserved_on_resume(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root)
   with self.exporter(pdf,root) as e:e.accept(self.meta(0));e.finish();path=e.paths[0]
   path.write_bytes(b'user changed this file')
   with self.exporter(pdf,root) as e:e.accept(self.meta(0));e.finish()
   self.assertEqual(path.read_bytes(),b'user changed this file');self.assertEqual(len(list((root/'out').rglob('*.pdf'))),2)
 def test_cmd_auto_really_exports_during_scan_callback(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root);args=Namespace(input=str(pdf),out=str(root/'work'),export_out=str(root/'out'),version='V011',top_ratio=.4,max_pages=None,outline=None,rescan=False)
   rows=[self.meta(0),self.meta(1,True),self.meta(2,car='E202')]
   def scan(*a,**kw):
    for i,row in enumerate(rows):
     kw['on_page'](row)
     if i==2:self.assertEqual(len(list((root/'out').rglob('*.pdf'))),1)
    return rows
   with patch.object(app,'scan_pdf',side_effect=scan),patch.object(app,'active_outline',return_value=None):self.assertEqual(app.cmd_auto(args),0)
   self.assertEqual(len(list((root/'out').rglob('*.pdf'))),2)
 def test_skipped_input_pages_stop_instead_of_silently_losing_pages(self):
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
   root=Path(tmp);pdf=self.source(root)
   with self.exporter(pdf,root) as e:
    e.accept(self.meta(0))
    with self.assertRaises(ValueError):e.accept(self.meta(2))
