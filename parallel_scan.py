"""Ordered checkpoints, bounded parallel OCR and exact-visual-page reuse. Never infer duplicate metadata from similar layouts."""
import copy,hashlib,json,os,struct,sys,time
from pathlib import Path
from collections import deque
from concurrent.futures import ProcessPoolExecutor,wait,FIRST_COMPLETED
from functools import partial
import fitz

_ENGINE=None
_PDF=None
_STAT=None
_DEBUG=None
_RATIO=.4
_RULES=None
_PLACES=None
_MODE="metadata"

def resources():
    cores=os.cpu_count() or 1;available=0
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        try:
            size=wintypes.DWORD(0);fn=ctypes.windll.kernel32.GetLogicalProcessorInformationEx
            fn(0,None,ctypes.byref(size));buffer=ctypes.create_string_buffer(size.value)
            if fn(0,buffer,ctypes.byref(size)):
                pos=0;physical=0
                while pos+8<=size.value:
                    relation,length=struct.unpack_from('II',buffer.raw,pos)
                    if length<8:break
                    physical+=relation==0;pos+=length
                if physical:cores=physical
        except Exception:pass
        class Memory(ctypes.Structure):
            _fields_=[('length',wintypes.DWORD),('load',wintypes.DWORD)]+[(k,ctypes.c_ulonglong) for k in ['total','available','page_total','page_available','virtual_total','virtual_available','extended']]
        try:
            memory=Memory();memory.length=ctypes.sizeof(memory)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):available=memory.available
        except Exception:pass
    else:
        try:
            quota,period=Path('/sys/fs/cgroup/cpu.max').read_text().split()
            if quota!='max':cores=min(cores,max(1,int(quota)//int(period)))
        except (OSError,ValueError):pass
        try:
            for line in Path('/proc/meminfo').read_text().splitlines():
                if line.startswith('MemAvailable:'):available=int(line.split()[1])*1024
            maximum=Path('/sys/fs/cgroup/memory.max').read_text().strip()
            if maximum!='max':available=min(available,max(0,int(maximum)-int(Path('/sys/fs/cgroup/memory.current').read_text())))
        except (OSError,ValueError):pass
    return cores,available

def choose_budget(pages,cores,available,spec):
    auto=1
    if pages>=8 and cores>=4 and available>=3*1024**3:auto=2
    if pages>=16 and cores>=8 and available>=6*1024**3:auto=4
    requested=int(spec.get('workers',0) or 0)
    workers=min(max(1,requested),auto) if requested else auto
    threads=max(1,min(4,cores//workers))
    return {'workers':workers,'threads':threads,'cores':cores,'available_gb':round(available/1024**3,2)}

def exact_key(page,image_hashes=None):
    """Require a single unmasked, unannotated raster and hash its bytes plus its actual page rendering."""
    if page.rotation or page.first_annot is not None or page.get_text().strip() or page.get_drawings():return None
    images=page.get_images(full=True)
    if len(images)!=1 or images[0][1]:return None
    xref=images[0][0];rects=page.get_image_rects(xref)
    if len(rects)!=1 or (rects[0]&page.rect).get_area()<page.rect.get_area()*.9:return None
    image_hashes={} if image_hashes is None else image_hashes
    if xref not in image_hashes:image_hashes[xref]=hashlib.sha256(page.parent.extract_image(xref)['image']).digest()
    pix=page.get_pixmap(matrix=fitz.Matrix(1,1),alpha=False)
    return hashlib.sha256(image_hashes[xref]+str((tuple(page.rect),pix.width,pix.height)).encode()+pix.samples).hexdigest()

def sources_for(doc,count,enabled=True,stats=None):
    from page_reuse import plan
    return plan(doc,count,enabled,stats)


def _initialize(root,threads,pdf,stat,debug,quiet,ratio=.4,task_mode="metadata"):
    global _ENGINE,_PDF,_STAT,_DEBUG,_RATIO,_RULES,_PLACES,_MODE
    if quiet:
        sys.stdout=open(os.devnull,'w',encoding='utf-8');sys.stderr=sys.stdout
    root=Path(root)
    if (root/'selective_engine.json').is_file():
        from selective_ocr import SelectiveOCR
        _ENGINE=SelectiveOCR(root,inference_threads=threads)
    else:
        import split_experiments as app
        from legacy_ocr import LegacyOCR
        from location_catalog import load
        app._OCR=LegacyOCR(inference_threads=threads);_ENGINE=None
        _RULES=app.load_confirmed_rules();_PLACES=load(root/'locations.csv')
    _PDF=pdf;_STAT=stat;_DEBUG=debug;_RATIO=ratio;_MODE=task_mode

def _recognize(index):
    from dataclasses import asdict
    stat=os.stat(_PDF)
    if (stat.st_size,stat.st_mtime_ns)!=_STAT:raise RuntimeError('识别期间输入PDF发生改变，请重新处理')
    started=time.perf_counter()
    try:
        with fitz.open(_PDF) as doc:
            debug=Path(_DEBUG) if _DEBUG else None
            if _MODE=='vehicles':
                from vehicle_merger import read_vehicle
                import split_experiments as app
                meta=read_vehicle(doc[index],index,_ENGINE if _ENGINE is not None else app.get_ocr(),debug)
            elif _ENGINE is not None:meta=_ENGINE.read_metadata(doc[index],index,debug)
            else:
                from split_experiments import scan_one_page
                meta=scan_one_page(doc[index],index,_RATIO,debug,_RULES,_PLACES)
        row=asdict(meta);row['_recognition_seconds']=time.perf_counter()-started
        return row
    except Exception as exc:raise RuntimeError('第'+str(index+1)+'页并行识别失败：'+str(exc)) from exc

def ordered_rows(count,sources,cached,recognize,workers=1,executor_factory=None,pause=lambda:False):
    """Yield in page order even when workers finish out of order. Retain raw empty rows for correct continuation inheritance."""
    ready={i:copy.deepcopy(row) for i,row in enumerate(cached[:count])}
    jobs=deque(sorted({sources[i] for i in range(len(ready),count) if sources[i] not in ready}))
    pool=None;futures={}
    def check_pause():
        if pause():raise InterruptedError('已暂停：等待当前并行任务结束，已完成页可恢复')
    def pump():
        while pool is not None and jobs and len(futures)<workers:
            index=jobs.popleft();futures[pool.submit(recognize,index)]=index
    try:
        if jobs and workers>1:
            pool=executor_factory();pump()
        for i in range(count):
            check_pause();source=sources[i]
            if i<len(cached):row=copy.deepcopy(cached[i])
            else:
                if source not in ready:
                    if pool is None:
                        index=jobs.popleft()
                        if index!=source:raise RuntimeError('OCR任务顺序异常')
                        ready[source]=recognize(source)
                    else:
                        while source not in ready:
                            check_pause();done,_=wait(futures,timeout=.25,return_when=FIRST_COMPLETED)
                            for future in done:
                                index=futures.pop(future);ready[index]=future.result()
                            pump()
                row=copy.deepcopy(ready[source]);row['page_index']=i
                if source!=i:
                    row['continuation_head']=-1
                    row['note']=';'.join(filter(None,[row.get('note',''),'同图复用：第'+str(source+1)+'页（扫描图及页面显示完全相同）']))
            yield row
    finally:
        if pool is not None:
            for future in futures:future.cancel()
            pool.shutdown(wait=True)

def scan(pdf,top_ratio,max_pages,debug_dir,resume_dir,root,on_page=None,task_mode="metadata"):
    from scan_checkpoint import Checkpoint,identity,hash_file
    from split_experiments import PageMeta
    from contextlib import ExitStack
    import multiprocessing
    root=Path(root);pdf=Path(pdf).resolve();config=root/'selective_engine.json'
    if not config.is_file():config=root/'legacy_engine.json'
    spec=json.loads(config.read_text(encoding='utf-8'))
    stat=os.stat(pdf);stat=(stat.st_size,stat.st_mtime_ns);started=time.perf_counter()
    with ExitStack() as stack:
        doc=stack.enter_context(fitz.open(str(pdf)));count=doc.page_count if max_pages is None else min(doc.page_count,max_pages)
        signature=dict(identity(pdf,top_ratio,root),task_mode=task_mode)
        checkpoint=stack.enter_context(Checkpoint(resume_dir,signature)) if resume_dir else None
        cached=checkpoint.rows[:count] if checkpoint else []
        print('正在检查扫描图及恢复进度，请稍候…',flush=True)
        planning={}
        indices=sources_for(doc,count,spec.get('reuse_exact_pages',True),planning) if len(cached)<count else list(range(count))
        unique=len({indices[i] for i in range(len(cached),count) if indices[i]>=len(cached)})
        cores,memory=resources();budget=choose_budget(unique,cores,memory,spec)
        print(f'批量计划：总页数{count}，已恢复{len(cached)}页，需要OCR {unique}张不同扫描图，同图复用{count-len(cached)-unique}页；并行{budget["workers"]}路，每路{budget["threads"]}线程。',flush=True)
        pause_path=Path(resume_dir).parent/'pause-request' if resume_dir else None
        def pause():
            if pause_path and pause_path.exists():
                pause_path.unlink();return True
            return False
        initializing=time.perf_counter()
        if budget['workers']==1 and unique:_initialize(str(root),budget['threads'],str(pdf),stat,str(debug_dir) if debug_dir else None,False,top_ratio,task_mode)
        if os.name=='nt':
            executable=Path(sys.executable).with_name('pythonw.exe')
            if executable.is_file():multiprocessing.set_executable(str(executable))
        def factory():return ProcessPoolExecutor(max_workers=budget['workers'],mp_context=multiprocessing.get_context('spawn'),initializer=_initialize,initargs=(str(root),budget['threads'],str(pdf),stat,str(debug_dir) if debug_dir else None,True,top_ratio,task_mode))
        from record_groups import atomic_json
        def metrics(**extra):
            if debug_dir:
                try:atomic_json(Path(debug_dir)/'batch-performance.json',dict(budget,pages=count,restored=len(cached),ocr_unique=unique,identical_page_reuse=count-len(cached)-unique,**planning,**extra))
                except OSError:pass
        ocr_started=time.perf_counter();task_seconds=0.0
        metrics(recognized_pages=len(cached),scan_seconds=round(ocr_started-started,2))
        planning['parent_model_initialization_seconds']=round(time.perf_counter()-initializing,3) if budget['workers']==1 else 0
        rows=[];done_sources=set()
        for i,row in enumerate(ordered_rows(count,indices,cached,_recognize,budget['workers'],factory,pause)):
            duration=row.pop('_recognition_seconds',0.0)
            if indices[i]==i and i>=len(cached):task_seconds+=duration
            if checkpoint and i>=len(cached):checkpoint.append(row)
            meta=PageMeta(**row);rows.append(meta)
            if on_page:on_page(meta)
            print(f'[{i+1}/{count}] {meta.filename_base}'+(' [同图复用]' if indices[i]!=i and i>=len(cached) else ''),flush=True)
            if i>=len(cached):done_sources.add(indices[i])
            if (i+1)%5==0 or i+1==count:metrics(recognized_pages=i+1,ocr_task_seconds=round(task_seconds,2),ocr_stage_seconds=round(time.perf_counter()-ocr_started,2),scan_seconds=round(time.perf_counter()-started,2))
            if (i+1)%10==0:
                elapsed=time.perf_counter()-started
                remaining_unique=len({indices[j] for j in range(i+1,count) if indices[j]>i})
                remaining=remaining_unique*elapsed/max(1,len(done_sources))
                print(f'进度{i+1}/{count}，已用{elapsed:.1f}秒；尚需OCR {remaining_unique}张不同图，粗略剩余{remaining/60:.1f}分钟',flush=True);fitz.TOOLS.store_shrink(100)
        if hash_file(pdf)!=signature['pdf_sha256']:raise RuntimeError('识别期间原PDF发生改变，结果未导出')
        metrics(recognized_pages=count,ocr_task_seconds=round(task_seconds,2),ocr_stage_seconds=round(time.perf_counter()-ocr_started,2),scan_seconds=round(time.perf_counter()-started,2))
        return rows
