import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import fitz
import record_groups as rg
import split_experiments as app
import outline_catalog as oc
from location_catalog import load,resolve
from recognition_aliases import correct_vehicle

class ExportUpdateTests(unittest.TestCase):
    def fixture(self,root):
        pdf=root/'original.pdf'
        with fitz.open() as doc:
            doc.new_page().insert_text((30,40),'original');doc.save(str(pdf))
        group=rg.make_group(1,1,{'experiment':'加速性能试验记录表','vehicle':'A205','time_code':'20260723','location_raw':'西藏山南'})
        plan={'schema':1,'mode':'mixed','source':app.pdf_identity(pdf),'pdf_path':str(pdf),'groups':[group],'catalog_signature':rg.catalog_signature(None)}
        return pdf,plan
    def test_export_succeeds_when_directory_rename_is_denied(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(app,'active_outline',return_value=None),patch.object(Path,'rename',side_effect=PermissionError(5,'denied')),contextlib.redirect_stdout(io.StringIO()):
            root=Path(tmp);pdf,plan=self.fixture(root)
            folder,rows=rg.export_plan(pdf,plan,root/'export',require_confirmation=False)
            self.assertTrue((folder/rows[0]['相对路径']).is_file())
            self.assertEqual(json.loads((folder/'导出状态.json').read_text())['status'],'complete')
            self.assertEqual(rows[0]['人工确认'],'否');self.assertFalse(plan['groups'][0]['confirmed'])
    def test_missing_fields_export_as_unknown_in_fast_mode_but_strict_blocks(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(app,'active_outline',return_value=None),contextlib.redirect_stdout(io.StringIO()):
            root=Path(tmp);pdf,plan=self.fixture(root);plan['groups'][0].update(vehicle='',time_code='',place='')
            with self.assertRaises(ValueError):rg.export_plan(pdf,plan,root/'strict')
            folder,rows=rg.export_plan(pdf,plan,root/'fast',require_confirmation=False)
            self.assertEqual(rows[0]['车辆文件夹'],'车号待核对');self.assertIn('字段缺失',rows[0]['核对提示'])
    def test_failure_keeps_already_written_pdf(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(app,'active_outline',return_value=None),contextlib.redirect_stdout(io.StringIO()):
            root=Path(tmp);pdf,plan=self.fixture(root);real=rg.atomic_json
            def fail_manifest(path,data):
                if Path(path).name=='已确认分组.json':raise OSError('blocked manifest')
                return real(path,data)
            with patch.object(rg,'atomic_json',side_effect=fail_manifest):
                with self.assertRaisesRegex(OSError,'blocked manifest'):rg.export_plan(pdf,plan,root/'export',require_confirmation=False)
            folders=list((root/'export').glob('导出_*'));self.assertEqual(len(folders),1)
            self.assertEqual(len(list(folders[0].rglob('*.pdf'))),1)
            self.assertEqual(json.loads((folders[0]/'导出状态.json').read_text())['status'],'failed')
    def test_fast_mode_still_blocks_page_gaps(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(app,'active_outline',return_value=None):
            root=Path(tmp);pdf,plan=self.fixture(root);plan['groups'][0]['start']=2
            with self.assertRaises(ValueError):rg.export_plan(pdf,plan,root/'out',require_confirmation=False)
    def test_confirmed_exact_aliases_only(self):
        for raw in ['西货山有','西瀚峨']:self.assertEqual(resolve(raw,load())[0],'西藏山南')
        self.assertEqual(resolve('西藏拉萨',load())[0],'西藏拉萨')
        self.assertEqual(correct_vehicle('3204')[0],'E204');self.assertEqual(correct_vehicle('420')[0],'A205')
        self.assertEqual(correct_vehicle('B204')[0],'B204');self.assertEqual(correct_vehicle('3205')[0],'3205')
    def test_outline_project_record_suffix_and_ambiguity(self):
        cat=oc.Catalog([oc.make_entry('3.1','中心转向性能试验')],Path('unused'))
        self.assertEqual(cat.match('中心转向性能试验项目记录表').number,'3.1')
        cat.entries.append(oc.make_entry('4.1','中心转向性能试验项目记录表'))
        # Exact title remains authoritative; distinct duplicate normalized matches must not guess.
        self.assertEqual(cat.match('中心转向性能试验记录表').number,'')
