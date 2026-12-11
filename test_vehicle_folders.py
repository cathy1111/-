import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import fitz
import split_experiments as app
import record_groups as rg
from vehicle_folders import vehicle_folder_name

class VehicleFolderTests(unittest.TestCase):
    def test_classify_by_vehicle_letters_preserving_full_car_in_name(self):
        for vehicle,expected in [('A204','A车'),('A205','A车'),('B101','B车'),('C301','C车'),('D401','D车'),('E202','E车'),('F601','F车'),('Ａ２０４','A车'),(' a-204 ','A车'),('A车','A车'),('AB123','AB车')]:
            self.assertEqual(vehicle_folder_name(vehicle),expected)
        for value in ['','未知','204','../A','A204/B101','A204 B101',None,'UNKNOWN']:
            self.assertEqual(vehicle_folder_name(value),'车号待核对')
    def meta(self,index,vehicle):return app.PageMeta(index,'加速性能试验记录表',vehicle,'','20260723','河北官厅','','')
    def pdf(self,root,pages=6):
        path=root/'input.pdf'
        with fitz.open() as doc:
            for index in range(pages):doc.new_page(width=120,height=180).insert_text((10,40),'PAGE-'+str(index+1))
            doc.save(str(path))
        return path
    def test_per_page_routes_to_folders_and_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root);cars=['A204','A205','B101','C301','E202','F601'];metas=[self.meta(i,car) for i,car in enumerate(cars)]
            with contextlib.redirect_stdout(io.StringIO()):first=app.split_pdf(pdf,metas,root/'out','V011');second=app.split_pdf(pdf,metas,root/'out','V011')
            self.assertEqual([p.parent.name for p in first],['A车','A车','B车','C车','E车','F车'])
            self.assertEqual(len(list((root/'out').rglob('*.pdf'))),12);self.assertFalse(set(first)&set(second))
            self.assertTrue(all(car in p.name for car,p in zip(cars,first)))
            for index,p in enumerate(first):
                with fitz.open(str(p)) as doc:self.assertIn('PAGE-'+str(index+1),doc[0].get_text())
    def test_unknown_car_is_not_inferred_from_experiment_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,1);meta=self.meta(0,'未知');meta.experiment='A车加速性能试验记录表'
            with contextlib.redirect_stdout(io.StringIO()):written=app.split_pdf(pdf,[meta],root/'out','V011')
            self.assertEqual(written[0].parent.name,'车号待核对');self.assertFalse((root/'out/A车').exists())
    def test_multi_page_batch_manifest_matches_vehicle_subfolders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);pdf=self.pdf(root,6);metas=[self.meta(0,'A204'),self.meta(3,'E202')]
            with patch.object(app,'active_outline',return_value=None):
                plan={'schema':1,'mode':'mixed','source':app.pdf_identity(pdf),'pdf_path':str(pdf),'catalog_signature':rg.catalog_signature(None),'groups':rg.suggest(metas,6),'page_metadata':{}}
                for index in range(2):rg.confirm_group(plan,index)
                with contextlib.redirect_stdout(io.StringIO()):folder,rows=rg.export_plan(pdf,plan,root/'out')
            self.assertEqual([r['车辆文件夹'] for r in rows],['A车','E车']);self.assertEqual([r['页数'] for r in rows],[3,3])
            for row in rows:
                self.assertEqual(Path(row['相对路径']).parts[0],row['车辆文件夹'])
                with fitz.open(str(folder/row['相对路径'])) as doc:self.assertEqual(len(doc),3)
            self.assertTrue((folder/'分组导出清单.csv').is_file());self.assertTrue((folder/'已确认分组.json').is_file())
if __name__=='__main__':unittest.main()
