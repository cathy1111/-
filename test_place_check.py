from pathlib import Path
import tempfile,unittest
from location_catalog import analyze,remember_place,load,resolve

class PlaceCheckTests(unittest.TestCase):
    def test_administrative_names_and_valid_places_not_rewritten(self):
        for value in ['西藏山南','西藏自治区山南市','北京市','河北省']:
            result=analyze(value,{})
            self.assertEqual(result['status'],'行政区划名称命中',value);self.assertEqual(result['value'],value)
    def test_nearby_candidate_never_silently_changes_raw_value(self):
        result=analyze('西藏山楠',{})
        self.assertEqual(result['value'],'西藏山楠');self.assertIn('西藏山南',result['candidates']);self.assertEqual(result['status'],'待核对')
    def test_out_of_catalog_and_overseas_places_not_forced_to_china(self):
        for value in ['巴黎','东京','某未登记试验场','AB??123']:
            self.assertEqual(analyze(value,{})['value'],value)
    def test_site_dictionary_can_be_maintained_offline_and_rejects_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'sites.csv';remember_place('北京某试验场','北亰某试验场',path)
            self.assertEqual(resolve('北亰某试验场',load(path))[0],'北京某试验场')
            with self.assertRaises(ValueError):remember_place('别的试验场','北亰某试验场',path)
            self.assertEqual(resolve('北亰某试验场',load(path))[0],'北京某试验场')
    def test_absent_dataset_is_not_claimed_outside_china(self):
        result=analyze('新试验场',{},Path('/absent/location/data.json'))
        self.assertIn('不代表境外',result['note']);self.assertEqual(result['value'],'新试验场')
