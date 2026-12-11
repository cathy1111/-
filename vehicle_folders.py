"""Route files only from the actual vehicle field, never from a title or PDF name."""
from pathlib import Path
import re
import unicodedata

def vehicle_folder_name(vehicle):
    value=re.sub(r'\s+','',unicodedata.normalize('NFKC',str(vehicle or ''))).upper()
    if value.endswith('车'):value=value[:-1]
    match=re.fullmatch(r'([A-Z]{1,3})-?\d{1,6}',value)
    if match:return match.group(1)+'车'
    if re.fullmatch(r'[A-Z]',value):return value+'车'
    return '车号待核对'

def vehicle_directory(root,vehicle):
    folder=Path(root)/vehicle_folder_name(vehicle);folder.mkdir(exist_ok=True,parents=True);return folder
