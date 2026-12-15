"""Export closed record groups during OCR, keeping an unfinished tail for continuation pages."""
import copy,hashlib,json,time,uuid
from dataclasses import asdict
from pathlib import Path
import fitz
from auto_continuations import inherit_continuations
from record_groups import atomic_json
from scan_checkpoint import hash_file
from outline_manager_backend import InstanceLock

class LiveExporter:
    def __init__(self,pdf,work,output,version,catalog):
        self.pdf=Path(pdf);self.work=Path(work);self.output=Path(output);self.version=version;self.catalog=catalog
        self.groups=[];self.export_seconds=0.0;self.verification_seconds=0.0;self.pending=[];self.seen=-1;self.paths=[];self.complete=False;self.source_hash=hash_file(pdf)
        namespace=hashlib.sha256((self.source_hash+str(self.output.resolve())+version).encode()).hexdigest()
        self.ledger_path=self.work/'live-exports'/(namespace+'.json');self.ledger={}
        locks=self.output.parent/'work/export-locks';locks.mkdir(parents=True,exist_ok=True)
        self.lock=InstanceLock(locks/(hashlib.sha256(str(self.output.resolve()).encode()).hexdigest()[:24]+'.lock'))
    def __enter__(self):
        if not self.lock.acquire():raise RuntimeError('另一个导出任务正在写入此目录，请等待完成')
        try:
            self.output.mkdir(parents=True,exist_ok=True)
            if self.ledger_path.is_file():self.ledger=json.loads(self.ledger_path.read_text(encoding='utf-8'))
            self.doc=fitz.open(str(self.pdf));self.stat=(self.pdf.stat().st_size,self.pdf.stat().st_mtime_ns)
            self.status()
            print('已启用边识别边导出：下一科目开始时导出上一完整科目，最后一组结束时导出。',flush=True)
            return self
        except BaseException:self.lock.release();raise
    def accept(self,raw):
        if raw.page_index<=self.seen:return
        if raw.page_index!=self.seen+1:raise ValueError('连续导出页码不连续，已停止以避免漏页')
        self.seen=raw.page_index
        meta=copy.deepcopy(raw)
        joined=self.pending+[meta];inherit_continuations(joined)
        if self.pending and meta.continuation_head!=self.pending[0].page_index:
            self.flush()
        self.pending.append(meta);self.status()
    def status(self,error=''):
        # OPTIONAL_PROGRESS_NONFATAL
        try:
            atomic_json(self.work/'live-export-status.json',{'complete':self.complete,'recognized_pages':self.seen+1,'exported_pdfs':len(self.paths),
                'export_seconds':round(self.export_seconds,2),'pending_pages':[m.page_index+1 for m in self.pending],'files':[str(p) for p in self.paths],'error':error,'updated':time.time()})
        except OSError as exc:
            if not getattr(self,'_progress_warning',False):
                print('Progress status temporarily unavailable; PDF export continues: '+str(exc),flush=True)
                self._progress_warning=True
    def flush(self):
        if not self.pending:return
        started=time.perf_counter()
        import split_experiments as app
        from batch_constraints import assess
        from vehicle_folders import vehicle_directory
        metas=copy.deepcopy(self.pending)
        for m in metas:assess(m)
        inherit_continuations(metas);app.attach_outline(metas,self.catalog)
        meta=metas[0];app.refresh_filename(meta);pages=[m.page_index for m in metas]
        key=hashlib.sha256(json.dumps({'source':self.source_hash,'pages':pages,'name':meta.filename_base,'quality':meta.quality_status,'version':self.version},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        record=self.ledger.get(key,{})
        dest=self.output/record['path'] if record.get('path') else None
        valid=False
        if dest and dest.is_file():
            if record.get('sha256'):valid=hash_file(dest)==record['sha256']
            else:
                try:
                    with fitz.open(str(dest)) as d:valid=d.metadata.get('subject')=='TrialRecords-live:'+key and d.page_count==len(pages)
                except Exception:pass
        if valid:
            print('保留已导出：'+str(dest.relative_to(self.output)),flush=True)
        else:
            target=self.output/'待核对' if meta.quality_status in ['待核对','续页信息缺失'] else self.output
            folder=vehicle_directory(target,meta.vehicle)
            if dest is None or dest.exists():dest=app.unique_filename(folder,meta.filename_base+'-'+self.version,{})
            self.ledger[key]={'path':str(dest.relative_to(self.output)),'pages':[p+1 for p in pages],'state':'writing'}
            atomic_json(self.ledger_path,self.ledger)
            temporary=dest.with_name(uuid.uuid4().hex+'.part')
            stat=self.pdf.stat()
            if (stat.st_size,stat.st_mtime_ns)!=self.stat:raise RuntimeError('输入PDF在处理中发生改变，请恢复原文件后重试')
            try:
                with fitz.open() as result:
                    for i in pages:result.insert_pdf(self.doc,from_page=i,to_page=i)
                    result.set_metadata({'subject':'TrialRecords-live:'+key,'creator':'TrialRecords incremental export'})
                    result.save(str(temporary))
                temporary.replace(dest)
            finally:
                if temporary.exists():temporary.unlink()
            print('已实时导出：'+str(dest.relative_to(self.output))+'（页'+str(pages[0]+1)+'—'+str(pages[-1]+1)+'）',flush=True)
        self.ledger[key]={'path':str(dest.relative_to(self.output)),'pages':[p+1 for p in pages],'state':'complete','sha256':hash_file(dest)}
        atomic_json(self.ledger_path,self.ledger);self.paths.append(dest)
        self.groups.append(dict(asdict(meta),pages=pages,path=str(dest),sha256=self.ledger[key]['sha256']))
        self.pending=[];self.export_seconds+=time.perf_counter()-started;self.status()
    def finish(self):
        if hash_file(self.pdf)!=self.source_hash:raise RuntimeError('原PDF发生变化，保留已导出结果，请使用未修改原件重试')
        self.flush()
        started=time.perf_counter()
        from output_quality import verify
        verify(self.work,self.groups,self.seen+1,self.doc.page_count)
        self.verification_seconds=time.perf_counter()-started
        self.complete=True;self.status()
    def __exit__(self,kind,error,tb):
        try:self.status(str(error) if error else '')
        finally:self.doc.close();self.lock.release()
        if error:print('识别尚未完成；已实时导出的'+str(len(self.paths))+'份PDF已保留，当前未闭合科目将在继续识别后导出。',flush=True)
