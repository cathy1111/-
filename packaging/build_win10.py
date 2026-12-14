"""Build a Windows 10 x64 PP-OCRv5 portable trial, tested on a modern Windows runner; user Win10 validation still required."""
import hashlib
import json
import shutil
import subprocess
import sys
import sysconfig
import urllib.request
import zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
FILES=['desktop_app.py','outline_manager.py','outline_manager_backend.py','split_experiments.py','outline_catalog.py','vehicle_outlines.py','full_outline_pdf.py','demo_vehicle_data.py','field_rules.json','location_catalog.py','locations.csv','scan_checkpoint.py','win10_diagnostics.py','record_groups.py','record_group_window.py','multipage_demo.py','vehicle_folders.py','recognition_aliases.py','vehicle_aliases.csv','modern_ocr.py']

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def build():
    assert sys.platform=='win32' and sys.version_info[:2]==(3,10),'Build using CPython 3.10 x64 on Windows'
    payload=ROOT/'dist/TrialRecords-Win10';payload.mkdir(parents=True,exist_ok=True)
    for name in FILES:shutil.copy2(ROOT/name,payload/name)
    p=payload/'record_group_window.py';p.write_text(p.read_text(encoding='utf-8').replace('V1.6.5','V1.6.6-Win10'),encoding='utf-8')
    for name in ['desktop_app.py','outline_manager.py']:
        p=payload/name;s=p.read_text(encoding='utf-8')
        if name=='desktop_app.py':
            s=s.replace("VERSION='1.6.0'","VERSION='1.6.6-Win10 Trial'")
            s=s.replace("logging.basicConfig(filename=str(ROOT/'logs/desktop_app.log'),encoding='utf-8',level=logging.INFO)","logging.basicConfig(handlers=[logging.FileHandler(str(ROOT/'logs/desktop_app.log'),encoding='utf-8')],level=logging.INFO)")
        else:
            s=s.replace("logging.basicConfig(filename=str(ROOT/'logs'/'outline_manager.log'),level=logging.INFO,encoding='utf-8',format='%(asctime)s %(levelname)s %(message)s')","logging.basicConfig(handlers=[logging.FileHandler(str(ROOT/'logs'/'outline_manager.log'),encoding='utf-8')],level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')")
        p.write_text(s,encoding='utf-8')
    p=payload/'split_experiments.py';s=p.read_text(encoding='utf-8');anchor='    global _OCR\n'
    assert s.count(anchor)==1
    import ast
    function=next(node for node in ast.parse(s).body if isinstance(node,ast.FunctionDef) and node.name=='get_ocr')
    lines=s.splitlines(keepends=True)
    replacement="def get_ocr():\n    global _OCR\n    if _OCR is None:\n        from modern_ocr import ModernOCR\n        _OCR=ModernOCR()\n    return _OCR\n"
    s=''.join(lines[:function.lineno-1])+replacement+''.join(lines[function.end_lineno:])
    s=s.replace('PROGRAM_VERSION = "1.6.2"','PROGRAM_VERSION = "1.6.6-Win10 Trial"');p.write_text(s,encoding='utf-8')
    runtime=payload/'runtime';base=Path(sys.base_prefix);runtime.mkdir(exist_ok=True)
    for name in ['python.exe','pythonw.exe','python3.dll','python310.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt']:
        if (base/name).is_file():shutil.copy2(base/name,runtime/name)
    # Bundle app-local redistributable CRT DLLs from the installed VS redistributables, not arbitrary System32 DLLs.
    crt=[]
    for prefix in [Path('C:/Program Files/Microsoft Visual Studio/2022'),Path('C:/Program Files (x86)/Microsoft Visual Studio/2022')]:
        crt.extend(prefix.glob('*/VC/Redist/MSVC/*/x64/Microsoft.VC143.CRT'))
    if not crt:raise RuntimeError('Visual C++ app-local redistributable directory not found on build runner')
    for dll in sorted(crt)[-1].glob('*.dll'):shutil.copy2(dll,runtime/dll.name)
    for name in ['DLLs','tcl']:shutil.copytree(base/name,runtime/name,dirs_exist_ok=True)
    shutil.copytree(base/'Lib',runtime/'Lib',ignore=shutil.ignore_patterns('site-packages','__pycache__','test','tests'),dirs_exist_ok=True)
    shutil.copytree(Path(sysconfig.get_paths()['purelib']),runtime/'Lib/site-packages',ignore=shutil.ignore_patterns('__pycache__'),dirs_exist_ok=True)
    (runtime/'python310._pth').write_text('Lib\nDLLs\nLib/site-packages\n..\nimport site\n',encoding='ascii')
    engine=payload/'models';engine.mkdir(exist_ok=True)
    model_specs={
      'det':('PP-OCRv5/det/ch_PP-OCRv5_mobile_det.onnx','4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae'),
      'rec':('PP-OCRv5/rec/ch_PP-OCRv5_rec_server_infer.onnx','e09385400eaaaef34ceff54aeb7c4f0f1fe014c27fa8b9905d4709b65746562a'),
      'cls':('PP-OCRv4/cls/ch_ppocr_mobile_v2.0_cls_infer.onnx','e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c')}
    files={}
    for key,(relative,expected) in model_specs.items():
        target=engine/Path(relative).name
        url='https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.4.0/onnx/'+relative
        with urllib.request.urlopen(url,timeout=180) as response,target.open('wb') as stream:shutil.copyfileobj(response,stream)
        if digest(target)!=expected:raise RuntimeError('OCR model SHA mismatch: '+str(target))
        files[key]=target.relative_to(payload).as_posix()
    (payload/'modern_engine.json').write_text(json.dumps({'engine':'PP-OCRv5 ONNX CPU','models':files,'sha256':{k:v[1] for k,v in model_specs.items()}},indent=2),encoding='utf-8')
    shutil.copytree(ROOT/'place_data',payload/'place_data',dirs_exist_ok=True)
    script='@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\nif not exist logs mkdir logs\r\n"%~dp0runtime\\python.exe" "%~dp0win10_diagnostics.py" > "%~dp0logs\\startup-check.txt" 2>&1\r\nif not "%errorlevel%"=="0" goto failed\r\nstart "" "%~dp0runtime\\pythonw.exe" "%~dp0desktop_app.py"\r\nexit /b\r\n:failed\r\necho Compatibility check failed. See logs\\startup-check.txt.\r\necho Windows 10/11 x64 required. See logs for the actual failure.\r\npause\r\n'
    (payload/'Start.bat').write_bytes(script.encode('ascii'));(payload/'启动软件.bat').write_bytes(script.encode('ascii'))
    check='@echo off\r\ncd /d "%~dp0"\r\n"%~dp0runtime\\python.exe" "%~dp0win10_diagnostics.py"\r\npause\r\n';(payload/'检查运行环境.bat').write_bytes(check.encode('ascii'))
    for src in ['WIN10_GUIDE.md','SCALE_LOCATION_FIX.md','MULTIPAGE_GUIDE.md','VEHICLE_FOLDER_GUIDE.md']:shutil.copy2(ROOT/'packaging'/src,payload/src)
    (payload/'THIRD_PARTY_NOTICES.txt').write_text('Python: PSF License, runtime/LICENSE.txt.\nRapidOCR 3.4.2: Apache-2.0. Model distribution: RapidAI/RapidOCR v3.4.0. PaddleOCR: Apache-2.0.\nMicrosoft Visual C++ runtime DLLs: app-local redistributables supplied with Visual Studio; Microsoft license applies.\nInstalled package licenses retained in runtime/Lib/site-packages.\nAdministrative name data and license: place_data/SOURCE.txt and LICENSE.txt.\nNo actual trial records or real outlines included.\n',encoding='utf-8')
    return payload

def package():
    payload=ROOT/'dist/TrialRecords-Win10';target=ROOT/'dist/TrialRecords-Win10-x64-Portable.zip'
    import runpy
    generate_demo=runpy.run_path(str(ROOT/'demo_vehicle_data.py'))['generate_demo']
    generate_demo(payload/'examples/multi_vehicle')
    runpy.run_path(str(ROOT/'multipage_demo.py'))['generate'](payload)
    for car in 'ABCDEF':
        subprocess.run([str(payload/'runtime/python.exe'),str(payload/'split_experiments.py'),'import-outline','--vehicle',car,
            '--input',str(payload/'examples/multi_vehicle/full_outlines'/(car+'_outline.pdf')),'--out',str(payload)],check=True)
    verification = """
from pathlib import Path
from argparse import Namespace
import tempfile,shutil
import vehicle_outlines as vo
import outline_catalog as oc
from split_experiments import cmd_import_outline
root=Path.cwd()
bank=vo.VehicleBank.load(root/'outlines')
assert set(bank.catalogs)==set('ABCDEF')
assert all(c.example and len(c.entries)==3 for c in bank.catalogs.values())
with tempfile.TemporaryDirectory() as temp:
    folder=Path(temp)
    shutil.copytree(root/'outlines',folder/'outlines')
    real=folder/'real_A.csv'
    real.write_text('大纲序号,科目名称'+chr(10)+'9.1,加速性能试验记录表'+chr(10),encoding='utf-8-sig')
    cmd_import_outline(Namespace(input=str(real),out=str(folder),vehicle='A'))
    replaced=vo.VehicleBank.load(folder/'outlines')
    a=replaced.select('A204')[1];b=replaced.select('B101')[1]
    assert not a.example and b.example
    assert a.match('加速性能试验记录表').number=='9.1'
    assert not oc.prefix_filename('记录','9.1',True,a.example).startswith('示例')
    assert oc.prefix_filename('记录','2.3',True,b.example).startswith('示例')
print('PRELOADED_OUTLINES_AND_REAL_REPLACEMENT: PASS')
"""
    subprocess.run([str(payload/'runtime/python.exe'),'-c',verification],cwd=str(payload),check=True)

    (payload/'examples/multi_vehicle/README.txt').write_text('全部为示例，不是真实业务资料。\nA至F示例大纲已预先导入，无需手动导入示例。\n返回主窗口选择mixed_vehicle_records_scan.pdf，识别生成预览，核对保存关闭后点击导出PDF。\n正式使用时在界面导入真实大纲，示例编号不能用于正式归档。\n',encoding='utf-8-sig')
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        for p in payload.rglob('*'):
            if p.is_file():z.write(p,'TrialRecords-Win10/'+p.relative_to(payload).as_posix())
    (target.parent/'SHA256SUMS-Win10.txt').write_text(digest(target)+'  '+target.name+'\n',encoding='ascii')
    print(str(target)+' '+str(target.stat().st_size),flush=True)
if __name__=='__main__':
    if '--package-only' in sys.argv:package()
    else:build()
