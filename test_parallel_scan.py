import unittest,copy,time,tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import fitz
from PIL import Image
from io import BytesIO
from parallel_scan import ordered_rows,sources_for,choose_budget

class ParallelTests(unittest.TestCase):
    def row(self,i):return {'page_index':i,'vehicle':'A204' if i==0 else 'B201','time_code':'20260723','note':'','continuation_head':-1}
    def test_out_of_order_completion_still_yields_original_order(self):
        def recognize(i):time.sleep(.03 if i==0 else .002);return self.row(i)
        rows=list(ordered_rows(5,list(range(5)),[],recognize,2,lambda:ThreadPoolExecutor(2)))
        self.assertEqual([r['page_index'] for r in rows],list(range(5)))
    def test_exact_duplicates_recognized_once_but_every_page_returned(self):
        called=[]
        def recognize(i):called.append(i);return self.row(i)
        rows=list(ordered_rows(6,[0,1,0,1,0,1],[],recognize,2,lambda:ThreadPoolExecutor(2)))
        self.assertEqual(sorted(called),[0,1]);self.assertEqual(len(rows),6)
        self.assertEqual([r['vehicle'] for r in rows],['A204','B201']*3)
        self.assertEqual([r['page_index'] for r in rows],list(range(6)))
    def test_resumed_page_can_supply_later_duplicates_without_ocr(self):
        def reject(i):raise AssertionError('OCR must not repeat')
        rows=list(ordered_rows(3,[0,0,0],[self.row(0)],reject))
        self.assertEqual([r['page_index'] for r in rows],[0,1,2])
    def test_empty_identical_continuations_do_not_inherit_first_car(self):
        empty={'page_index':1,'vehicle':'','time_code':'','note':'','continuation_head':-1}
        rows=list(ordered_rows(4,[0,1,2,1],[],lambda i:copy.deepcopy(empty) if i==1 else self.row(i)))
        self.assertEqual(rows[1]['vehicle'],'');self.assertEqual(rows[3]['vehicle'],'');self.assertEqual(rows[3]['continuation_head'],-1)
    def test_pause_does_not_schedule_entire_batch(self):
        calls=[];state={'stop':False}
        def recognize(i):calls.append(i);return self.row(i)
        iterator=ordered_rows(100,list(range(100)),[],recognize,2,lambda:ThreadPoolExecutor(2),lambda:state['stop'])
        self.assertEqual(next(iterator)['page_index'],0);state['stop']=True
        with self.assertRaises(InterruptedError):next(iterator)
        self.assertLess(len(calls),10)
    def test_budget_respects_cpu_memory_and_small_jobs(self):
        gb=1024**3
        self.assertEqual(choose_budget(300,2,8*gb,{})['workers'],1)
        self.assertEqual(choose_budget(300,4,4*gb,{})['workers'],2)
        self.assertEqual(choose_budget(300,8,8*gb,{})['workers'],4)
        self.assertEqual(choose_budget(300,8,1*gb,{})['workers'],1)
        self.assertEqual(choose_budget(4,8,8*gb,{})['workers'],1)
    def test_visually_different_pages_are_not_reused(self):
        stream=BytesIO();Image.new('RGB',(80,100),'white').save(stream,format='JPEG')
        with fitz.open() as doc:
            p=doc.new_page(width=80,height=100);xref=p.insert_image(p.rect,stream=stream.getvalue())
            p=doc.new_page(width=80,height=100);p.insert_image(p.rect,stream=stream.getvalue())
            p=doc.new_page(width=80,height=100);p.insert_image(p.rect,stream=stream.getvalue());p.insert_text((5,20),'A205')
            p=doc.new_page(width=80,height=100);p.insert_image(p.rect,stream=stream.getvalue());p.draw_line((0,0),(50,50))
            self.assertEqual(sources_for(doc,4),[0,0,2,3])
    def test_single_worker_does_not_require_process_pool(self):
        rows=list(ordered_rows(2,[0,1],[],self.row,1,lambda:(_ for _ in ()).throw(AssertionError('pool not needed'))))
        self.assertEqual(len(rows),2)
