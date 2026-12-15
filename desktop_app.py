"""Offline desktop entry: outline management, preview review, and PDF export."""
import json
import logging
import os
import queue
import subprocess
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from outline_manager_backend import worker_interpreter,InstanceLock

ROOT=Path(__file__).resolve().parent
VERSION='1.6.0'

class DesktopApp:
    def __init__(self,root):
        self.root=root;self.busy=False;self.events=queue.Queue();self.path=tk.StringVar()
        root.title('试验记录智能归档工具 v'+VERSION);root.geometry('960x700');root.minsize(820,580)
        root.protocol('WM_DELETE_WINDOW',self.close)
        frame=ttk.Frame(root,padding=20);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='试验记录智能归档工具',font=('Microsoft YaHei UI',19,'bold')).pack(anchor='w')
        ttk.Label(frame,text='本地OCR · 边识别边导出 · 多页归档 · 运行无需联网').pack(anchor='w',pady=(6,16))
        buttons=ttk.Frame(frame);buttons.pack(fill='x')
        self.outline_button=ttk.Button(buttons,text='① 管理车辆大纲',command=self.outlines);self.outline_button.pack(side='left',padx=4)
        self.group_button=ttk.Button(buttons,text='可选高级分组',command=self.groups)
        ttk.Button(buttons,text='生成示例资料',command=lambda:self.run('demo')).pack(side='left',padx=4)
        ttk.Button(buttons,text='车号/地点范围',command=self.constraints).pack(side='left',padx=4)
        ttk.Button(buttons,text='打开输出目录',command=self.open_out).pack(side='left',padx=4)
        ttk.Button(buttons,text='按车辆合并',command=self.vehicles).pack(side='left',padx=4)
        ttk.Button(buttons,text='科目别名',command=self.aliases).pack(side='left',padx=4)
        ttk.Button(buttons,text='质量报告',command=self.quality).pack(side='left',padx=4)
        ttk.Label(frame,text='自动续页规则：四项首页信息均缺失的连续页，合并到前一份完整记录；不要求手动确认。',wraplength=890).pack(anchor='w',pady=(12,0))
        ttk.Label(frame,text='② 选择原始记录PDF（自动识别单页及连续续页）').pack(anchor='w',pady=(22,5))
        row=ttk.Frame(frame);row.pack(fill='x')
        ttk.Entry(row,textvariable=self.path,state='readonly').pack(side='left',fill='x',expand=True)
        self.choose=ttk.Button(row,text='选择PDF',command=self.pick);self.choose.pack(side='left',padx=8)
        actions=ttk.Frame(frame);actions.pack(fill='x',pady=16)
        self.preview=ttk.Button(actions,text='③ 自动识别并导出PDF',command=lambda:self.run('auto'));self.preview.pack(side='left',padx=4)
        ttk.Button(actions,text='查看清单（可选）',command=self.review).pack(side='left',padx=4)
        self.export=ttk.Button(actions,text='按已有清单重新导出',command=lambda:self.run('split'));self.export.pack(side='left',padx=4)
        self.pause_button=ttk.Button(actions,text='暂停识别',command=self.pause,state='disabled');self.pause_button.pack(side='left',padx=4)
        self.status=tk.StringVar(value='选择PDF后点击③；完整科目边识别边导出，当前末组等待续页判断。')
        ttk.Label(frame,textvariable=self.status,wraplength=890).pack(anchor='w',pady=5)
        self.performance=tk.StringVar(value='运行统计：等待处理')
        ttk.Label(frame,textvariable=self.performance,wraplength=890).pack(anchor='w')
        self._metric_tick=0;self._run_started=None;self._elapsed=0
        self.progress=ttk.Progressbar(frame,mode='indeterminate');self.progress.pack(fill='x',pady=8)
        self.log=tk.Text(frame,height=15,wrap='word',state='disabled');self.log.pack(fill='both',expand=True)
        ttk.Label(frame,text='工作目录：'+str(ROOT)).pack(anchor='w',pady=(10,0))
        try:self.path.set(json.loads((ROOT/'desktop_state.json').read_text(encoding='utf-8')).get('pdf',''))
        except (OSError,ValueError):pass
        root.after(100,self.poll)
    def vehicles(self):
        if self.busy:messagebox.showinfo('正在处理','请先暂停并结束当前任务。');return
        exe=Path(worker_interpreter());windowed=exe.with_name('pythonw.exe') if os.name=='nt' else exe
        subprocess.Popen([str(windowed if windowed.exists() else exe),str(ROOT/'vehicle_splitter_app.py')],cwd=str(ROOT))
    def aliases(self):
        if self.busy:messagebox.showinfo('正在处理','请暂停并结束当前任务后维护科目别名。');return
        from subject_aliases import show_editor
        show_editor(self.root,ROOT)
    def quality(self):
        if self.busy:messagebox.showinfo('正在处理','本批完成后生成报告；已导出的文件可从输出目录查看。');return
        path=ROOT/'work/current/output-audit.csv'
        if not path.exists():messagebox.showinfo('尚无报告','完整处理后会自动生成报告；处理中可先打开输出目录。');return
        self.open_file(path)
    def constraints(self):
        if self.busy:messagebox.showinfo('正在处理','请等待任务结束后修改范围。');return
        from batch_constraints import load,validate
        from record_groups import atomic_json
        path=ROOT/'batch_constraints.json';fallback=ROOT/'batch_constraints.defaults.json'
        data=load(path if path.exists() else fallback)
        window=tk.Toplevel(self.root);window.title('批次车号与地点候选范围');window.geometry('720x610')
        enabled=tk.BooleanVar(value=data.get('enabled',True));ttk.Checkbutton(window,text='启用候选范围校验；不确定结果放入待核对目录',variable=enabled).pack(anchor='w',padx=12,pady=8)
        ttk.Label(window,text='完整车号（逗号或换行分隔）').pack(anchor='w',padx=12)
        cars=tk.Text(window,height=6);cars.pack(fill='x',padx=12);cars.insert('1.0',', '.join(data.get('vehicles',[])))
        ttk.Label(window,text='试验地点（每行一个，可自行增加）').pack(anchor='w',padx=12,pady=(8,0))
        places=tk.Text(window,height=8);places.pack(fill='both',expand=True,padx=12);places.insert('1.0','\n'.join(data.get('places',[])))
        dates={}
        for key,label in [('date_min','最早日期 YYYYMMDD（可留空）'),('date_max','最晚日期 YYYYMMDD（可留空）')]:
            row=ttk.Frame(window);row.pack(fill='x',padx=12,pady=4);ttk.Label(row,text=label,width=35).pack(side='left');value=tk.StringVar(value=data.get(key,''));ttk.Entry(row,textvariable=value).pack(side='left');dates[key]=value
        def save():
            import re
            try:
                result=validate({'enabled':enabled.get(),'vehicles':re.split(r'[，,;；\s]+',cars.get('1.0','end')),'places':re.split(r'[，,;；\n]+',places.get('1.0','end')),**{k:v.get() for k,v in dates.items()}})
                atomic_json(path,result);window.destroy();self.status.set('候选范围已保存；点击③重新识别即可应用到本批记录。')
            except Exception as exc:messagebox.showerror('不能保存',str(exc),parent=window)
        ttk.Button(window,text='保存范围',command=save).pack(pady=10)
    def open_file(self,path):
        if os.name=='nt':os.startfile(str(path))
        else:subprocess.Popen(['xdg-open',str(path)])
    def outlines(self):
        exe=Path(worker_interpreter());windowed=exe.with_name('pythonw.exe') if os.name=='nt' else exe
        subprocess.Popen([str(windowed if windowed.exists() else exe),str(ROOT/'outline_manager.py')],cwd=str(ROOT))
    def groups(self):
        if self.busy:return
        exe=Path(worker_interpreter());windowed=exe.with_name('pythonw.exe') if os.name=='nt' else exe
        subprocess.Popen([str(windowed if windowed.exists() else exe),str(ROOT/'record_group_window.py')],cwd=str(ROOT))
    def pick(self):
        value=filedialog.askopenfilename(title='选择原始记录PDF',filetypes=[('PDF','*.pdf')])
        if value:
            self.path.set(value)
            (ROOT/'desktop_state.json').write_text(json.dumps({'pdf':value},ensure_ascii=False),encoding='utf-8')
    def review(self):
        path=ROOT/'work/current/preview.csv'
        if not path.exists():messagebox.showinfo('尚无清单','请先识别生成预览清单。');return
        self.open_file(path)
    def open_out(self):
        path=ROOT/'out';path.mkdir(exist_ok=True);self.open_file(path)
    def pause(self):
        if self.busy and getattr(self,'task_mode','') in ['preview','auto']:
            folder=ROOT/'work/current';folder.mkdir(exist_ok=True,parents=True)
            (folder/'pause-request').write_text('pause',encoding='ascii')
            self.pause_button.configure(state='disabled');self.status.set('正在等待当前页完成后暂停，进度会保留。')
    def run(self,mode):
        if self.busy:return
        if mode!='demo' and not Path(self.path.get()).is_file():messagebox.showwarning('请选择PDF','请选择现有原始记录PDF。');return
        args=[worker_interpreter(),str(ROOT/'split_experiments.py')]
        if mode=='demo':args+=['make-demo','--out',str(ROOT/'examples/multi_vehicle')]
        else:args+=[mode,'--input',self.path.get(),'--out',str(ROOT/'work/current'),'--export-out',str(ROOT/'out'),'--version','V011']
        import time
        self._run_started=time.perf_counter();self._metric_tick=0;self._elapsed=0
        self.task_mode=mode
        pending=ROOT/'work/current/pause-request'
        if pending.exists():pending.unlink()
        self.pause_button.configure(state='normal' if mode in ['preview','auto'] else 'disabled')
        self.busy=True;self.preview.configure(state='disabled');self.export.configure(state='disabled');self.choose.configure(state='disabled');self.outline_button.configure(state='disabled');self.group_button.configure(state='disabled');self.progress.start(15)
        self.status.set('正在处理，请稍候。关闭前请等当前任务完成。')
        def worker():
            try:
                env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
                with subprocess.Popen(args,cwd=str(ROOT),env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0) as proc:
                    for line in proc.stdout:self.events.put(('log',line))
                    code=proc.wait()
                self.events.put(('done',(code,mode)))
            except Exception as exc:self.events.put(('log',str(exc)+'\n'));self.events.put(('done',(1,mode)))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind=='log':
                    self.log.configure(state='normal');self.log.insert('end',value);self.log.see('end');self.log.configure(state='disabled');logging.info(value.rstrip())
                    if self.busy and ('已实时导出：' in value or '保留已导出：' in value):self.status.set(value.strip()+'；识别仍在继续，可打开输出目录查看。')
                else:
                    import time
                    self._elapsed=time.perf_counter()-self._run_started if self._run_started is not None else 0
                    self.busy=False;self.progress.stop();self.pause_button.configure(state='disabled')
                    for button in [self.preview,self.export,self.choose,self.outline_button,self.group_button]:button.configure(state='normal')
                    code,mode=value
                    self.status.set('已暂停，已导出的PDF已保留；再次点击③可继续。' if code==2 else '处理失败，已导出的PDF保留；请查看上方错误信息。' if code else ('处理完成：PDF已自动导出，清单可选查看。' if mode in ['preview','auto'] else '处理完成，请打开输出目录或示例目录查看。'))
        except queue.Empty:pass
        self._metric_tick+=1
        if self._metric_tick%10==0 and self._run_started is not None:
            import time
            try:
                work=ROOT/'work/current';live=json.loads((work/'live-export-status.json').read_text(encoding='utf-8'))
                try:perf=json.loads((work/'vehicle_debug/batch-performance.json').read_text(encoding='utf-8'))
                except (OSError,ValueError):perf={}
                self.performance.set('并行'+str(perf.get('workers','准备中'))+'路 | 已识别'+str(live['recognized_pages'])+'页 | 已导出'+str(live['exported_pdfs'])+'份 | 当前组'+str(len(live['pending_pages']))+'页 | 用时'+str(round(time.perf_counter()-self._run_started if self.busy else self._elapsed))+'秒')
            except (OSError,ValueError,KeyError):pass
        self.root.after(100,self.poll)
    def close(self):
        if self.busy:messagebox.showinfo('正在处理','请等当前任务完成后关闭，避免中断数据处理。');return
        self.root.destroy()

def main():
    (ROOT/'logs').mkdir(exist_ok=True)
    logging.basicConfig(filename=str(ROOT/'logs/desktop_app.log'),encoding='utf-8',level=logging.INFO)
    lock=InstanceLock(ROOT/'.desktop_app.lock')
    if not lock.acquire():
        if os.name=='nt':
            import ctypes
            h=ctypes.windll.user32.FindWindowW(None,'试验记录智能归档工具 v'+VERSION)
            if h:ctypes.windll.user32.ShowWindow(h,9);ctypes.windll.user32.SetForegroundWindow(h)
        return 0
    try:
        root=tk.Tk();DesktopApp(root);root.mainloop();return 0
    except Exception:
        logging.exception('Desktop startup failed')
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'详情保存在'+str(ROOT/'logs/desktop_app.log'),'软件启动失败',16)
        return 1
    finally:lock.release()

if __name__=='__main__':raise SystemExit(main())

