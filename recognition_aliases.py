"""User-confirmed exact OCR aliases, never fuzzy vehicle inference."""
import csv
from pathlib import Path
from location_catalog import normalized

def correct_vehicle(value,path=None):
    path=Path(path) if path else Path(__file__).resolve().parent/'vehicle_aliases.csv'
    if not value or not path.exists():return value,''
    mappings={}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            target=normalized(row['标准车号'])
            for alias in row['已确认误读'].replace('；',';').split(';'):
                key=normalized(alias)
                if key in mappings and mappings[key]!=target:raise ValueError('车号别名冲突：'+key)
                if key:mappings[key]=target
    result=mappings.get(normalized(value),value)
    return result,('按用户车号词典纠错：'+value+'→'+result+'；若存在同名纯数字车号请停用该词条') if result!=value else ''
