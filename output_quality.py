"""Check export structure and report naming exceptions without claiming OCR certainty."""
import csv,time
from pathlib import Path
import fitz
from record_groups import atomic_json
from scan_checkpoint import hash_file

def verify(work,groups,recognized,source_pages):
    work=Path(work);seen=set();issues=[];unmatched={};examples=0
    for group in groups:
        pages=group['pages'];overlap=seen.intersection(pages)
        if overlap:raise ValueError('导出分组页码重复：'+str(sorted(overlap)))
        seen.update(pages);path=Path(group['path'])
        with fitz.open(str(path)) as pdf:
            if pdf.page_count!=len(pages):raise ValueError('导出PDF页数不符：'+str(path))
        if hash_file(path)!=group['sha256']:raise ValueError('已导出PDF在验证前发生变化：'+str(path))
        missing=[label for key,label in [('experiment','试验科目'),('vehicle','车号'),('time_code','日期'),('location_raw','地点')] if not group.get(key) or group.get(key)=='未知']
        if group['outline_active'] and not group['outline_no']:
            missing.append('大纲编号');unmatched[(group['vehicle'],group['experiment'])]={'车辆':group['vehicle'],'记录表名称':group['experiment'],'候选科目':group.get('outline_candidates',''),'建议操作':'在科目别名中指定该车真实大纲科目；无正式依据则保留待匹配'}
        if group.get('outline_example'):examples+=1
        if missing:issues.append({'file':str(path),'missing':missing})
    if seen!=set(range(recognized)):raise ValueError('导出覆盖范围不完整：'+str(sorted(set(range(recognized))-seen)))
    report={'structure_status':'PASS','recognized_pages':recognized,'source_pages':source_pages,'unprocessed_source_pages':source_pages-recognized,
        'exported_pdfs':len(groups),'covered_pages':len(seen),'duplicate_pages':0,'readable_and_page_counts_checked':True,'file_hashes_checked':True,
        'naming_exception_files':len(issues),'unmatched_subjects':len(unmatched),'example_outline_files':examples,'naming_exceptions':issues,
        'limitation':'结构检查通过不代表手写识别正确；科目、车号、日期、地点仍可能误读。'}
    atomic_json(work/'quality-report.json',report)
    with (work/'output-audit.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['文件','起始页','结束页','页数','试验科目','车号','日期','地点','大纲编号','使用演示大纲'])
        for g in groups:writer.writerow([g['path'],g['pages'][0]+1,g['pages'][-1]+1,len(g['pages']),g['experiment'],g['vehicle'],g['time_code'],g['location_raw'],g['outline_no'],'是' if g.get('outline_example') else '否'])
    with (work/'unmatched-subjects.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['车辆','记录表名称','候选科目','建议操作']);w.writeheader();w.writerows(unmatched.values())
    print('导出完整性检查通过：覆盖'+str(len(seen))+'页、'+str(len(groups))+'份PDF；命名缺项'+str(len(issues))+'份，大纲未匹配科目'+str(len(unmatched))+'项。',flush=True)
    if examples:print('提示：'+str(examples)+'份使用演示大纲，请导入真实大纲后用于正式编号。',flush=True)
    return report
