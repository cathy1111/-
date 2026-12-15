"""Dedicated vehicle-only portable entry: one source PDF, one merged PDF per A-F vehicle."""
import os,sys,json,queue,subprocess,threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
ROOT=Path(__file__).resolve().parent

class VehicleSplitter:
    def __init__(self,root):
        self.root=root;self.busy=False;self.events=queue.Queue();self.path=tk.StringVar();self.process=None
        root.title('多车型PDF按车辆合并 V1.6.14');root.geometry('900x610')
        frame=ttk.Frame(root,padding=16);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='混合PDF → A车.pdf、B车.pdf、C车.pdf……',font=('Microsoft YaHei UI',17,'bold')).pack(anchor='w')
        ttk.Label(frame,text='只识别车号，不需要大纲、试验科目、日期或地点。各车页面保持原顺序；无法确定车号的页面单独输出。',wraplength=850).pack(anchor='w',pady=10)
        row=ttk.Frame(frame);row.pack(fill='x');ttk.Entry(row,textvariable=self.path).pack(side='left',fill='x',expand=True);self.pick_button=ttk.Button(row,text='选择混合PDF',command=self.pick);self.pick_button.pack(side='left',padx=8)
        controls=ttk.Frame(frame);controls.pack(fill='x',pady=12);self.start_button=ttk.Button(controls,text='开始按车辆合并',command=self.start);self.start_button.pack(side='left',padx=4)
        ttk.Button(controls,text='打开车辆输出目录',command=self.open_output).pack(side='left',padx=4)
        self.pause_button=ttk.Button(controls,text='暂停识别',command=self.pause,state='disabled');self.pause_button.pack(side='left',padx=4)
        self.status=tk.StringVar(value='完成整批车号识别后输出各车合并PDF；不拆成单科目文件。');ttk.Label(frame,textvariable=self.status,wraplength=850).pack(anchor='w')
        self.progress=ttk.Progressbar(frame,mode='indeterminate');self.progress.pack(fill='x',pady=10)
        self.log=tk.Text(frame,wrap='word',height=20);self.log.pack(fill='both',expand=True)
        root.protocol('WM_DELETE_WINDOW',self.close);root.after(100,self.poll)
    def pick(self):
        value=filedialog.askopenfilename(filetypes=[('PDF','*.pdf')])
        if value:self.path.set(value)
    def open_output(self):
        p=ROOT/'out_vehicles';p.mkdir(exist_ok=True)
        if os.name=='nt':os.startfile(str(p))
        else:subprocess.Popen(['xdg-open',str(p)])
    def pause(self):
        p=ROOT/'work/vehicles/current';p.mkdir(parents=True,exist_ok=True);(p/'pause-request').write_text('pause',encoding='ascii');self.pause_button.configure(state='disabled');self.status.set('等待当前任务完成后暂停；再次开始可恢复识别。')
    def start(self):
        if self.busy:return
        if not Path(self.path.get()).is_file():messagebox.showwarning('请选择PDF','请先选择原始混合PDF');return
        pending=ROOT/'work/vehicles/current/pause-request'
        if pending.exists():pending.unlink()
        self.busy=True;self.start_button.configure(state='disabled');self.pick_button.configure(state='disabled');self.pause_button.configure(state='normal');self.progress.start(15);self.status.set('正在分类。各车辆完整PDF在整批识别结束后生成。')
        input_pdf=self.path.get()
        def worker():
            try:
                from outline_manager_backend import worker_interpreter
                args=[worker_interpreter(),str(ROOT/'split_experiments.py'),'vehicles','--input',input_pdf,'--out',str(ROOT/'work/vehicles/current'),'--export-out',str(ROOT/'out_vehicles')]
                env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
                self.process=subprocess.Popen(args,cwd=str(ROOT),env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
                for line in self.process.stdout:self.events.put(('log',line))
                self.events.put(('done',self.process.wait()))
            except Exception as exc:self.events.put(('log',str(exc)+'\n'));self.events.put(('done',1))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind=='log':self.log.insert('end',value);self.log.see('end')
                else:
                    self.busy=False;self.progress.stop();self.start_button.configure(state='normal');self.pick_button.configure(state='normal');self.pause_button.configure(state='disabled');self.status.set('车辆分类完成，请打开输出目录。' if value==0 else '已暂停，可再次开始恢复。' if value==2 else '处理失败，请查看日志；已经写出的文件保留。')
        except queue.Empty:pass
        self.root.after(100,self.poll)
    def close(self):
        if self.busy:messagebox.showinfo('正在处理','请先暂停并等待任务结束后关闭。');return
        self.root.destroy()

def main():
    from outline_manager_backend import InstanceLock
    lock=InstanceLock(ROOT/'.vehicle_splitter.lock')
    if not lock.acquire():return
    try:
        root=tk.Tk();VehicleSplitter(root);root.mainloop()
    finally:lock.release()
if __name__=='__main__':main()
