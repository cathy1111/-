"""Explicit, user-confirmed multi-page records. Never infer approval from missing headers."""
import argparse
import csv
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import shutil
import uuid
import fitz
import split_experiments as app
from location_catalog import load as load_places,resolve
from outline_manager_backend import InstanceLock
from vehicle_folders import vehicle_directory

ROOT=Path(__file__).resolve().parent
FIELDS=('experiment','vehicle','time_code','place','outline_no')

def atomic_json(path,data):
    import time,os
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('w',encoding='utf-8') as stream:
            json.dump(data,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
        for attempt in range(7):
            try:
                temp.replace(path);break
            except OSError as exc:
                if not isinstance(exc,PermissionError) and getattr(exc,'winerror',None) not in (5,32,33):raise
                if attempt==6:raise
                time.sleep(min(.02*2**attempt,.3))
    finally:
        try:temp.unlink()
        except OSError:pass

def catalog_signature(catalog):
    if isinstance(catalog,app.vehicle_catalogs.VehicleBank):
        return {'mode':'vehicle','catalogs':{key:{'sha256':c.sha256,'example':c.example} for key,c in catalog.catalogs.items()}}
    return {'mode':'shared','sha256':catalog.sha256,'example':catalog.example} if catalog else {'mode':'none'}

def source_matches(plan,pdf):
    if app.pdf_identity(Path(pdf))!=plan['source']:raise ValueError('原PDF内容已改变，不能沿用旧分组；请重新生成分组建议')

def make_group(start,end,meta=None):
    meta=meta or {}
    return {'id':uuid.uuid4().hex[:16],'start':start,'end':end,'head_page':start,'confirmed':False,
        'experiment':meta.get('experiment','') if meta.get('experiment') not in ['未知',''] else '',
        'vehicle':meta.get('vehicle',''),'time_code':meta.get('time_code',''),'place':meta.get('location_raw',''),
        'outline_no':meta.get('outline_no',''),'source_note':meta.get('note',''),'reason':'分组建议，尚未人工确认'}

def page_metadata(plan,page):return plan.get('page_metadata',{}).get(str(page),{})

def suggest(metas,count):
    if not count:raise ValueError('PDF没有页面')
    starts=[1];reference=None
    for meta in metas:
        experiment=app.compact_text(meta.experiment)
        if not experiment or not app.TITLE_HINT_RE.search(experiment):continue
        if not any([meta.vehicle,meta.time_code,meta.location_raw]):continue
        observed={'experiment':experiment,'vehicle':meta.vehicle,'time_code':meta.time_code,'place':meta.location_raw}
        if reference is None:
            if meta.page_index!=0:starts.append(meta.page_index+1)
            reference=observed
        else:
            changed=experiment!=reference['experiment']
            conflicts=any(observed[k] and reference[k] and observed[k]!=reference[k] for k in ['vehicle','time_code','place'])
            if changed or conflicts:
                if meta.page_index+1 not in starts:starts.append(meta.page_index+1)
                reference=observed
            else:
                # Keep known header evidence for boundary hints, not for naming later groups.
                for key in ['vehicle','time_code','place']:
                    if not reference[key]:reference[key]=observed[key]
    starts=sorted(set(starts));by_page={m.page_index+1:asdict(m) for m in metas}
    return [make_group(start,(starts[i+1]-1 if i+1<len(starts) else count),by_page.get(start)) for i,start in enumerate(starts)]

def refresh_catalog(plan):
    signature=catalog_signature(app.active_outline())
    if signature!=plan.get('catalog_signature'):
        for group in plan['groups']:group['confirmed']=False;group['outline_no']=''
        for meta in plan.get('page_metadata',{}).values():meta['outline_no']=''
        plan['catalog_signature']=signature
        plan['notice']='大纲库发生变化，原分组确认已取消，请重新核对命名信息和序号'
        return True
    return False

def load_plan(path,pdf=None):
    if (Path(path).parent/'grouping-in-progress.json').exists():raise ValueError('分组识别尚未完成，请继续识别后再核对、导出；不能使用旧分组')
    plan=json.loads(Path(path).read_text(encoding='utf-8'))
    if plan.get('schema')!=1 or plan.get('mode') not in ['whole','mixed'] or not isinstance(plan.get('groups'),list):raise ValueError('分组文件格式无效')
    source_matches(plan,pdf or plan['pdf_path']);refresh_catalog(plan)
    from recognition_aliases import correct_vehicle
    for group in plan['groups']:
        if group.get('confirmed'):continue
        vehicle,note=correct_vehicle(group.get('vehicle',''))
        place,place_note=resolve(group.get('place',''),load_places())
        if vehicle!=group.get('vehicle') or place!=group.get('place'):
            group['vehicle']=vehicle;group['place']=place;group['outline_no']=''
            group['source_note']=';'.join(filter(None,[group.get('source_note',''),note,place_note]))
    return plan

def prepare(pdf,output,mode,reuse=True):
    pdf=Path(pdf).resolve();output=Path(output).resolve();source=app.pdf_identity(pdf)
    if source['pages']<1:raise ValueError('PDF没有页面')
    if mode not in ['whole','mixed']:raise ValueError('请选择整份PDF或多科目分组模式')
    work=output/('records_'+source['sha256'][:16]);work.mkdir(parents=True,exist_ok=True);path=work/'groups.json'
    lock=InstanceLock(work/'.prepare.lock')
    if not lock.acquire():raise RuntimeError('同一PDF正在另一个分组识别任务中处理')
    try:
        marker=work/'grouping-in-progress.json'
        if reuse and path.exists() and not marker.exists():
            saved=load_plan(path,pdf)
            if saved['mode']==mode:
                saved['pdf_path']=str(pdf);atomic_json(path,saved);return path
        pause=work/'pause-request'
        if pause.exists():pause.unlink()
        atomic_json(marker,{'input':str(pdf),'mode':mode,'source':source})
        print('GROUP_WORK='+str(work),flush=True)
        metas=app.scan_pdf(pdf,max_pages=1 if mode=='whole' else None,debug_dir=work/'field_debug',resume_dir=work/'scan_progress')
        catalog=app.active_outline();app.attach_outline(metas,catalog)
        groups=[make_group(1,source['pages'],asdict(metas[0]))] if mode=='whole' else suggest(metas,source['pages'])
        if app.pdf_identity(pdf)!=source:raise ValueError('识别期间原PDF已改变，请重新生成')
        plan={'schema':1,'mode':mode,'source':source,'pdf_path':str(pdf),'groups':groups,
            'catalog_signature':catalog_signature(catalog),'page_metadata':{str(m.page_index+1):asdict(m) for m in metas},
            'notice':'候选分界可能漏掉同名试验或误把续表当首页。请核对每组起止页；可免逐组确认导出，未确认的分组边界与字段请按需核对。'}
        if path.exists():shutil.copy2(path,work/'groups.previous.json')
        atomic_json(path,plan);marker.unlink();return path
    finally:lock.release()

def integer(value):
    if not str(value).isdigit():raise ValueError('起止页码必须是正整数')
    return int(value)

def group_range(group,count):
    start,end=integer(group['start']),integer(group['end'])
    if not 1<=start<=end<=count:raise ValueError('分组起止页码超出原PDF范围，或起始页大于结束页')
    return start,end

def validate_ranges(plan,confirmed=True):
    count=plan['source']['pages'];groups=plan['groups']
    if not groups:raise ValueError('没有分组')
    if plan.get('mode')=='whole' and len(groups)!=1:raise ValueError('整份PDF模式只能有一组；需拆分时请使用多科目模式')
    ids=[g['id'] for g in groups]
    if len(set(ids))!=len(ids):raise ValueError('分组编号重复')
    ordered=sorted(groups,key=lambda g:group_range(g,count)[0]);expected=1
    for group in ordered:
        start,end=group_range(group,count)
        if start!=expected:raise ValueError(f'第{expected}页附近存在漏页、重叠或重复分组，请调整起止页')
        if integer(group.get('head_page',start))!=start:raise ValueError('起始页已改变，请重新载入该页的首页信息并核对')
        if confirmed and group.get('confirmed') is not True:raise ValueError(f'第{start}～{end}页尚未人工确认，不能导出')
        expected=end+1
    if expected!=count+1:raise ValueError(f'原PDF共有{count}页，末尾仍有页面未分组')
    return ordered

def meta_for_group(group,catalog,allow_incomplete=False):
    experiment=str(group.get('experiment','')).strip();vehicle=app.parse_vehicle_value(str(group.get('vehicle','')))
    date=app.normalized_date_value(str(group.get('time_code','')));place=app.parse_place_value(str(group.get('place','')))
    if not allow_incomplete and (not experiment or experiment=='未知' or not vehicle or not date or not place):raise ValueError('请核对并补齐本组首页的科目、车号、有效日期和地点；不能默默套用上一组信息')
    place,_=resolve(place,load_places());start=integer(group['start'])
    if allow_incomplete:
        experiment=experiment or '未知科目'
    date=date or ''
    meta=app.PageMeta(page_index=start-1,experiment=experiment,vehicle=vehicle,time_raw=app.display_time(date[:4],date[4:6],date[6:]) if date else '',time_code=date,
        location_raw=place,group_key='|'.join([experiment,vehicle,date,place]),filename_base='',note=group.get('source_note',''))
    if isinstance(catalog,app.vehicle_catalogs.VehicleBank):
        app.vehicle_catalogs.apply_bank([meta],catalog);_,selected=catalog.select(vehicle)
    else:
        app.outlines.add_outline([meta],catalog);selected=catalog
    requested=str(group.get('outline_no','')).strip()
    if requested:
        requested=app.outlines.normalize_number(requested)
        if not selected or requested not in {e.number for e in selected.entries}:raise ValueError('填写的大纲序号不在该车当前大纲内；不能使用其他车辆的序号')
        meta.outline_no=requested
    app.refresh_filename(meta);return meta

def confirm_group(plan,index):
    refresh_catalog(plan)
    group=plan['groups'][index];group_range(group,plan['source']['pages'])
    if integer(group.get('head_page',0))!=integer(group['start']):raise ValueError('起始页变化后需重新核对该页信息')
    meta=meta_for_group(group,app.active_outline())
    group.update(experiment=meta.experiment,vehicle=meta.vehicle,time_code=meta.time_code,place=meta.location_raw,
        outline_no=meta.outline_no,filename=meta.filename_base+'-V011.pdf',example=meta.outline_example,confirmed=True)
    return group

def split_at(plan,page):
    if plan.get('mode')=='whole':raise ValueError('整份模式不拆分；请切换多科目模式后生成分组建议')
    page=integer(page)
    for index,group in enumerate(plan['groups']):
        start,end=group_range(group,plan['source']['pages'])
        if start<page<=end:
            group['end']=page-1;group['confirmed']=False
            new=make_group(page,end,page_metadata(plan,page));plan['groups'].insert(index+1,new);return new['id']
        if page==start:raise ValueError('该页已经是分组首页')
    raise ValueError('当前页不在可拆分的分组范围内')

def merge_next(plan,index):
    groups=plan['groups']
    if index+1>=len(groups):raise ValueError('没有下一组')
    first,second=groups[index:index+2];a,b=group_range(first,plan['source']['pages']);c,d=group_range(second,plan['source']['pages'])
    if b+1!=c:raise ValueError('只有相邻且不重叠的分组可以合并')
    first['end']=d;first['confirmed']=False;first['reason']='人工合并后，请重新确认范围和首页信息';del groups[index+1]

def export_plan(pdf,plan,work,version='V011',require_confirmation=True):
    pdf=Path(pdf).resolve();work=Path(work).resolve();source_matches(plan,pdf)
    if catalog_signature(app.active_outline())!=plan.get('catalog_signature'):raise ValueError('大纲库已变化，请重新载入分组、核对后确认')
    ordered=validate_ranges(plan,confirmed=require_confirmation);catalog=app.active_outline();metas=[meta_for_group(g,catalog,allow_incomplete=not require_confirmation) for g in ordered];version=app.normalize_version(version)
    work.mkdir(parents=True,exist_ok=True);lock=InstanceLock(work/'.export.lock')
    if not lock.acquire():raise RuntimeError('此PDF已有导出任务正在执行')
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6];final=work/('导出_'+stamp);staging=final
    try:
        staging.mkdir();atomic_json(staging/'导出状态.json',{'status':'incomplete','message':'导出尚未完成，请勿作为正式归档结果'});used={};manifest=[]
        with fitz.open(str(pdf)) as source:
            for group,meta in zip(ordered,metas):
                start,end=group_range(group,source.page_count);vehicle_dir=vehicle_directory(staging,meta.vehicle)
                destination=app.unique_filename(vehicle_dir,meta.filename_base+'-'+version,used.setdefault(vehicle_dir.name,{}))
                if start==1 and end==source.page_count:shutil.copyfile(str(pdf),str(destination))
                else:
                    with fitz.open() as new:
                        new.insert_pdf(source,from_page=start-1,to_page=end-1);new.save(str(destination))
                with fitz.open(str(destination)) as result:
                    if result.page_count!=end-start+1:raise RuntimeError('导出页数校验失败')
                manifest.append({'起始页':start,'结束页':end,'页数':end-start+1,'实验名称':meta.experiment,'车号':meta.vehicle,
                    '日期':meta.time_code,'地点':meta.location_raw,'文件名':destination.name,'车辆文件夹':vehicle_dir.name,'相对路径':destination.relative_to(staging).as_posix(),'是否示例':'是' if meta.outline_example else '否','大纲序号':meta.outline_no,'大纲候选':meta.outline_candidates,'原始首页备注':group.get('source_note',''),'人工确认':'是' if group.get('confirmed') else '否','核对提示':';'.join(filter(None,[meta.note,'未人工确认分组边界' if not group.get('confirmed') else '',meta.outline_status if not meta.outline_no else '', '字段缺失' if not all([meta.vehicle,meta.time_code,meta.location_raw]) else '']))})
                print(f'已生成待校验PDF第{start}～{end}页：{destination.relative_to(staging)}',flush=True);fitz.TOOLS.store_shrink(100)
        source_matches(plan,pdf)
        with (staging/'分组导出清单.csv').open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(manifest[0]));writer.writeheader()
            for row in manifest:writer.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in row.items()})
        atomic_json(staging/'已确认分组.json',{'source':plan['source'],'groups':ordered,'exported':manifest,'version':version,'catalog_signature':plan['catalog_signature']})
        atomic_json(staging/'导出状态.json',{'status':'complete','files':len(manifest),'manually_confirmed':all(g.get('confirmed') for g in ordered)});print('全部PDF保存并校验完成',flush=True);return final,manifest
    except BaseException as exc:
        if staging.exists():
            try:atomic_json(staging/'导出状态.json',{'status':'failed','error':str(exc),'message':'已保留生成文件；本批未完整完成，请检查，不要直接正式归档'})
            except OSError:pass
            print('导出未完成，已生成文件保留在：'+str(staging),flush=True)
        raise
    finally:lock.release()

def main():
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
    prepare_parser=sub.add_parser('prepare');prepare_parser.add_argument('--input',required=True);prepare_parser.add_argument('--out',required=True);prepare_parser.add_argument('--mode',choices=['whole','mixed'],required=True);prepare_parser.add_argument('--fresh',action='store_true')
    exporter=sub.add_parser('export');exporter.add_argument('--input',required=True);exporter.add_argument('--plan',required=True);exporter.add_argument('--version',default='V011');exporter.add_argument('--allow-unconfirmed',action='store_true');exporter.add_argument('--output')
    args=parser.parse_args()
    try:
        if args.command=='prepare':print('GROUP_PLAN='+str(prepare(args.input,args.out,args.mode,not args.fresh)),flush=True)
        else:
            plan=load_plan(args.plan,args.input);folder,_=export_plan(args.input,plan,Path(args.output) if args.output else Path(args.plan).parent,args.version,require_confirmation=not args.allow_unconfirmed);print('GROUP_EXPORT='+str(folder),flush=True)
        return 0
    except InterruptedError as exc:print(str(exc),flush=True);return 2
if __name__=='__main__':raise SystemExit(main())
