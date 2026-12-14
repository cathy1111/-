"""Review page boundaries and naming in a desktop window, not by editing CSV."""
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
import fitz
from PIL import Image,ImageTk
from outline_manager_backend import worker_interpreter,InstanceLock
import record_groups as backend

ROOT=Path(__file__).resolve().parent
MODES={'整个PDF只有一个科目（保留全部页）':'whole','PDF含多个科目（确认分组范围）':'mixed'}

class RecordGroupWindow:
    def __init__(self,root):
        self.root=root;self.pdf=None;self.page=0;self.page_count=0;self.plan=None;self.plan_path=None;self.current=None;self.loading=False;self.busy=False;self.dirty=False;self.pending_save=None;self.result_folder=None;self.events=queue.Queue()
        root.title('多页试验记录归档 V1.6.5');root.geometry(f'{min(1280,root.winfo_screenwidth()-40)}x{min(850,root.winfo_screenheight()-80)}');root.minsize(980,620);root.protocol('WM_DELETE_WINDOW',self.close)
        top=ttk.Frame(root,padding=10);top.pack(fill='x')
        self.controls=[]
        def button(parent,text,command):
            widget=ttk.Button(parent,text=text,command=command);widget.pack(side='left',padx=3);self.controls.append(widget);return widget
        button(top,'选择原始PDF',self.pick_pdf);button(top,'打开20＋15页示例',self.demo)
        self.mode=tk.StringVar();self.mode_box=ttk.Combobox(top,textvariable=self.mode,values=list(MODES),state='readonly',width=35);self.mode_box.pack(side='left',padx=5)
        button(top,'识别首页/生成或继续分组',lambda:self.prepare(False));button(top,'重新生成建议',lambda:self.prepare(True));button(top,'地点校验/词典',self.place_check)
        self.pdf_label=ttk.Label(root,text='先选择PDF，再明确选择“整份”或“多个科目”模式。',wraplength=1150);self.pdf_label.pack(anchor='w',padx=12)
        ttk.Label(root,text='分组建议不能代替人工判断。可直接导出建议分组，也可先手动核对；所有分组必须完整覆盖原PDF；不会把续页无条件归给上一科目。',wraplength=1150).pack(anchor='w',padx=12,pady=3)
        content=ttk.Frame(root,padding=8);content.pack(fill='both',expand=True)
        left=ttk.Frame(content);left.pack(side='left',fill='both',expand=True)
        nav=ttk.Frame(left);nav.pack(fill='x')
        button(nav,'上一页',lambda:self.turn(-1));button(nav,'下一页',lambda:self.turn(1));self.page_var=tk.StringVar(value='1');ttk.Entry(nav,textvariable=self.page_var,width=6).pack(side='left',padx=3);button(nav,'跳转',self.jump);button(nav,'查看本组末页',self.last_page);button(nav,'原PDF放大查看',lambda:self.open_file(self.pdf) if self.pdf else None)
        self.canvas=tk.Canvas(left,width=640,height=600,bg='#d5d5d5');hs=ttk.Scrollbar(left,orient='horizontal',command=self.canvas.xview);hs.pack(side='bottom',fill='x');vs=ttk.Scrollbar(left,orient='vertical',command=self.canvas.yview);vs.pack(side='right',fill='y');self.canvas.configure(xscrollcommand=hs.set,yscrollcommand=vs.set);self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<MouseWheel>',lambda event:self.canvas.yview_scroll(int(-event.delta/120),'units'))
        right=ttk.Frame(content,width=440,padding=(10,0));right.pack(side='right',fill='both')
        table=ttk.Frame(right);table.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(table,columns=('range','car','confirm'),show='tree headings',height=7,selectmode='browse')
        for key,label,width in [('#0','试验科目',210),('range','页码',80),('car','车号',70),('confirm','确认',70)]:self.tree.heading(key,text=label);self.tree.column(key,width=width,minwidth=50)
        tree_scroll=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview);self.tree.configure(yscrollcommand=tree_scroll.set);tree_scroll.pack(side='right',fill='y');self.tree.pack(side='left',fill='both',expand=True);self.tree.bind('<<TreeviewSelect>>',self.selected)
        edits=ttk.Frame(right);edits.pack(fill='x',pady=6);button(edits,'把当前页设为新首页',self.split_here);button(edits,'与下一组合并',self.merge)
        self.vars={};self.entries=[]
        for key,label in [('start','本组起始页'),('end','本组结束页'),('experiment','试验科目'),('vehicle','完整车号'),('time_code','日期（YYYYMMDD）'),('place','地点'),('outline_no','大纲序号（留空则自动匹配）')]:
            row=ttk.Frame(right);row.pack(fill='x',pady=2);ttk.Label(row,text=label,width=27).pack(side='left');var=tk.StringVar();self.vars[key]=var;entry=ttk.Entry(row,textvariable=var,width=25);entry.pack(side='left',fill='x',expand=True);self.entries.append(entry);var.trace_add('write',lambda *args,k=key:self.edited(k))
            if key=='start':entry.bind('<FocusOut>',lambda event:self.update_head())
        actions=ttk.Frame(right);actions.pack(fill='x',pady=6);button(actions,'更新并确认本组',self.confirm);button(actions,'保存分组草稿',self.save_draft)
        self.note=tk.StringVar(value='点击分组可查看首页和末页。');ttk.Label(right,textvariable=self.note,wraplength=430).pack(anchor='w')
        bottom=ttk.Frame(root,padding=10);bottom.pack(fill='x')
        self.pause_button=ttk.Button(bottom,text='暂停识别',command=self.pause,state='disabled');self.pause_button.pack(side='left',padx=3)
        self.require_confirmation=tk.BooleanVar(value=False)
        ttk.Checkbutton(bottom,text='仅允许已确认分组导出',variable=self.require_confirmation).pack(side='left')
        button(bottom,'导出PDF（可免确认）',self.export);ttk.Button(bottom,text='打开导出目录',command=self.open_results).pack(side='left',padx=3)
        self.status=tk.StringVar(value='默认可免逐组确认导出；未核对项会记入清单。');ttk.Label(bottom,textvariable=self.status,wraplength=760).pack(side='left',padx=8)
        logbar=ttk.Frame(root);logbar.pack(fill='x',padx=10)
        ttk.Button(logbar,text='展开完整日志',command=self.show_log).pack(side='left')
        ttk.Button(logbar,text='复制全部日志',command=self.copy_log).pack(side='left')
        self.log=tk.Text(root,height=5,state='disabled',wrap='word');self.log.pack(fill='x',padx=10,pady=(0,8));root.after(100,self.poll)
    def place_check(self):
        from location_catalog import analyze,remember_place
        window=tk.Toplevel(self.root);window.title('离线地点合理性检查与纠错词典');window.geometry('740x470')
        ttk.Label(window,text='本地行政区划与自定义场地校验；查不到不等于境外。候选不会自动替换。',wraplength=700).pack(pady=8)
        raw=tk.StringVar(value=self.vars['place'].get());ttk.Label(window,text='待检查地点').pack(anchor='w');ttk.Entry(window,textvariable=raw,width=70).pack(fill='x',padx=10)
        status=tk.StringVar();ttk.Label(window,textvariable=status,wraplength=700).pack(fill='x',padx=10,pady=8)
        choices=tk.Listbox(window,height=5);choices.pack(fill='both',expand=True,padx=10)
        standard=tk.StringVar();ttk.Label(window,text='核实后的标准地点（可手填或双击候选）').pack(anchor='w');ttk.Entry(window,textvariable=standard).pack(fill='x',padx=10)
        def check():
            try:
                report=analyze(raw.get());status.set(report['status']+'：'+report['note']);choices.delete(0,'end')
                for candidate in report['candidates']:choices.insert('end',candidate)
                standard.set(report['value'] if report['status']!='待核对' else '')
            except Exception as exc:messagebox.showerror('地点检查失败',str(exc),parent=window)
        choices.bind('<Double-Button-1>',lambda event:standard.set(choices.get(choices.curselection()[0])) if choices.curselection() else None)
        def apply():
            if self.busy:messagebox.showinfo('正在处理','请等待当前任务结束后修改。',parent=window);return
            if not standard.get().strip():return
            self.vars['place'].set(standard.get().strip());window.destroy()
        def remember():
            try:remember_place(standard.get(),raw.get());status.set('已保存本机地点词典；下次完整误读值命中时自动纠错。');check()
            except Exception as exc:messagebox.showerror('词典保存失败',str(exc),parent=window)
        bar=ttk.Frame(window);bar.pack(fill='x',pady=10)
        ttk.Button(bar,text='检查并显示候选',command=check).pack(side='left',padx=5)
        ttk.Button(bar,text='应用到当前组',command=apply).pack(side='left',padx=5)
        ttk.Button(bar,text='记住已核实地点/本次误读',command=remember).pack(side='left',padx=5)
        check()
    def copy_log(self):
        self.root.clipboard_clear();self.root.clipboard_append(self.log.get('1.0','end-1c'))
    def show_log(self):
        from tkinter.scrolledtext import ScrolledText
        window=tk.Toplevel(self.root);window.title('完整处理日志');window.geometry('1000x600')
        text=ScrolledText(window,wrap='word');text.pack(fill='both',expand=True);text.insert('1.0',self.log.get('1.0','end-1c'));text.configure(state='disabled')
        ttk.Button(window,text='复制全部日志',command=self.copy_log).pack()
    def open_file(self,path):
        if os.name=='nt':os.startfile(str(path))
        else:subprocess.Popen(['xdg-open',str(path)])
    def pick_pdf(self):
        if self.busy:return
        path=filedialog.askopenfilename(filetypes=[('PDF','*.pdf')])
        if path:self.set_pdf(path)
    def set_pdf(self,path):
        if self.plan and not self.save_draft():return False
        try:
            with fitz.open(str(path)) as doc:
                if doc.needs_pass or not len(doc):raise ValueError('PDF已加密或没有页面')
                count=len(doc)
        except Exception as exc:messagebox.showerror('无法打开PDF',str(exc));return False
        self.pdf=Path(path).resolve();self.page_count=count;self.page=0;self.plan=None;self.plan_path=None;self.current=None;self.dirty=False;self.result_folder=None;self.mode.set('');self.loading=True
        for var in self.vars.values():var.set('')
        self.loading=False;self.refresh();self.render();self.pdf_label.configure(text=self.pdf.name+f'（{count}页）');return True
    def render(self):
        if not self.pdf:return
        with fitz.open(str(self.pdf)) as doc:
            page=doc[self.page];pix=page.get_pixmap(matrix=fitz.Matrix(640/page.rect.width,640/page.rect.width),alpha=False)
        self.photo=ImageTk.PhotoImage(Image.frombytes('RGB',(pix.width,pix.height),pix.samples));self.canvas.delete('all');self.canvas.create_image(0,0,image=self.photo,anchor='nw');self.canvas.configure(scrollregion=(0,0,pix.width,pix.height));self.canvas.yview_moveto(0);self.page_var.set(str(self.page+1))
    def turn(self,delta):
        if not self.pdf:return
        self.page=max(0,min(self.page_count-1,self.page+delta));self.render()
    def jump(self):
        if not self.pdf:return
        try:n=backend.integer(self.page_var.get())
        except ValueError:return
        if 1<=n<=self.page_count:self.page=n-1;self.render()
    def last_page(self):
        group=self.current_group()
        if group:
            try:self.page=backend.group_range(group,self.page_count)[1]-1;self.render()
            except ValueError as exc:messagebox.showinfo('页码待调整',str(exc))
    def current_group(self):
        return next((g for g in self.plan['groups'] if g['id']==self.current),None) if self.plan else None
    def selected(self,event=None):
        selected=self.tree.selection()
        if not selected:return
        self.current=selected[0];group=self.current_group()
        if not group:return
        self.loading=True
        for key,var in self.vars.items():var.set(str(group.get(key,'')))
        self.loading=False;self.note.set('原始首页识别备注：'+(group.get('source_note') or '无')+'；修改任一项会取消本组确认。')
        try:self.page=backend.group_range(group,self.page_count)[0]-1;self.render()
        except ValueError:pass
    def refresh(self,select=None):
        for item in self.tree.get_children():self.tree.delete(item)
        if not self.plan:return
        for group in self.plan['groups']:
            self.tree.insert('','end',iid=group['id'],text=group.get('experiment') or '首页信息待核对',values=(f'{group["start"]}–{group["end"]}',group.get('vehicle',''),'已确认' if group.get('confirmed') else '待确认'))
        if select or self.current:
            key=select or self.current
            if self.tree.exists(key):self.tree.selection_set(key);self.tree.focus(key)
        self.summary()
    def summary(self):
        if not self.plan:return
        try:backend.validate_ranges(self.plan,confirmed=False);coverage='范围已覆盖全部页面'
        except ValueError as exc:coverage='范围待调整：'+str(exc)
        count=sum(g.get('confirmed') is True for g in self.plan['groups']);self.status.set(f'{len(self.plan["groups"])}组，已确认{count}组；'+coverage)
    def edited(self,key):
        if self.loading or self.busy:return
        group=self.current_group()
        if not group:return
        group.update({k:v.get() for k,v in self.vars.items()});group['confirmed']=False
        if key in ['experiment','vehicle']:
            group['outline_no']='';self.loading=True;self.vars['outline_no'].set('');self.loading=False
        self.dirty=True
        if self.tree.exists(group['id']):self.tree.item(group['id'],text=group.get('experiment') or '首页信息待核对',values=(f'{group["start"]}–{group["end"]}',group.get('vehicle',''),'待确认'))
        self.summary()
        if self.pending_save:self.root.after_cancel(self.pending_save)
        self.pending_save=self.root.after(600,self.auto_save)
    def update_head(self):
        if self.loading or self.busy:return
        group=self.current_group()
        if not group:return
        try:start=backend.integer(group['start'])
        except ValueError:return
        if start==group.get('head_page') or not 1<=start<=self.page_count:return
        fresh=backend.make_group(start,group['end'],backend.page_metadata(self.plan,start));group.update({key:fresh.get(key,'') for key in backend.FIELDS});group['head_page']=start;group['source_note']=fresh['source_note'];group['confirmed']=False
        self.loading=True
        for key in backend.FIELDS:self.vars[key].set(str(group.get(key,'')))
        self.loading=False;self.dirty=True;self.note.set('起始页已改变，命名信息已从新首页重新载入；缺少的信息请人工核对填写。');self.refresh(group['id'])
    def auto_save(self):
        self.pending_save=None
        if self.dirty and not self.busy:self.save_draft()
    def save_draft(self):
        if not self.plan or not self.plan_path or self.busy:return False
        try:backend.atomic_json(self.plan_path,self.plan);self.dirty=False;return True
        except Exception as exc:messagebox.showerror('分组保存失败',str(exc));return False
    def confirm(self):
        if self.busy or not self.plan:return
        self.update_head();group=self.current_group()
        if not group:return
        try:
            if backend.refresh_catalog(self.plan):raise ValueError(self.plan['notice'])
            backend.validate_ranges(self.plan,confirmed=False)
            backend.confirm_group(self.plan,self.plan['groups'].index(group));self.dirty=True
            if not self.save_draft():group['confirmed']=False;self.dirty=True
            self.refresh(group['id'])
        except Exception as exc:self.refresh(group['id']);messagebox.showwarning('尚不能确认',str(exc))
    def split_here(self):
        if self.busy or not self.plan:return
        try:key=backend.split_at(self.plan,self.page+1);self.dirty=True;self.save_draft();self.refresh(key)
        except Exception as exc:messagebox.showinfo('无法拆分',str(exc))
    def merge(self):
        if self.busy or not self.plan:return
        group=self.current_group()
        if not group:return
        try:backend.merge_next(self.plan,self.plan['groups'].index(group));self.dirty=True;self.save_draft();self.refresh(group['id'])
        except Exception as exc:messagebox.showinfo('无法合并',str(exc))
    def load_project(self,path):
        plan=backend.load_plan(path,self.pdf);self.plan=plan;self.plan_path=Path(path);self.mode.set(next(k for k,v in MODES.items() if v==plan['mode']));self.current=None;self.dirty=False;self.refresh(plan['groups'][0]['id'] if plan['groups'] else None);self.note.set(plan.get('notice',''))
    def prepare(self,fresh=False):
        if self.busy:return
        if not self.pdf:messagebox.showinfo('请选择PDF','先选择原始记录PDF。');return
        mode=MODES.get(self.mode.get())
        if not mode:messagebox.showinfo('请选择处理方式','请选择整个PDF一个科目，或一个PDF含多个科目。');return
        if fresh and not messagebox.askyesno('重新生成分组建议','会替换当前分组建议及确认状态，并保留上一份分组备份。是否重新生成？'):return
        if self.plan and not self.save_draft():return
        args=[worker_interpreter(),str(ROOT/'record_groups.py'),'prepare','--input',str(self.pdf),'--out',str(ROOT/'out'),'--mode',mode]
        if fresh:args+=['--fresh']
        self.run(args,'prepare')
    def export(self):
        if self.busy or not self.plan:return
        if MODES.get(self.mode.get())!=self.plan['mode']:messagebox.showinfo('处理方式已改变','请先重新生成该模式的分组建议。');return
        self.update_head()
        try:
            if (self.plan_path.parent/'grouping-in-progress.json').exists():raise ValueError('识别尚未完成，请继续识别；不能导出旧分组')
            if backend.refresh_catalog(self.plan):
                self.dirty=True;self.save_draft();self.refresh();raise ValueError(self.plan['notice'])
            backend.validate_ranges(self.plan,confirmed=self.require_confirmation.get());backend.source_matches(self.plan,self.pdf)
        except Exception as exc:messagebox.showwarning('不能导出',str(exc));return
        if not self.save_draft():return
        folder=filedialog.askdirectory(title='选择PDF导出位置（可选择D盘文件夹）',initialdir=str(self.plan_path.parent))
        if not folder:return
        args=[worker_interpreter(),str(ROOT/'record_groups.py'),'export','--input',str(self.pdf),'--plan',str(self.plan_path),'--version','V011','--output',folder]
        if not self.require_confirmation.get():args+=['--allow-unconfirmed']
        self.run(args,'export')
    def run(self,args,kind):
        self.active_work=None
        self.busy=True;self.task_kind=kind;self.status.set('正在识别/处理，请等待；可直接导出或手动核对建议分组。')
        for widget in self.controls+self.entries:widget.configure(state='disabled')
        self.mode_box.configure(state='disabled');self.pause_button.configure(state='disabled')
        def worker():
            try:
                with subprocess.Popen(args,cwd=str(ROOT),env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf-8'),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0) as proc:
                    for line in proc.stdout:self.events.put(('log',line))
                    code=proc.wait()
                self.events.put(('done',(code,kind)))
            except Exception as exc:self.events.put(('log',str(exc)+'\n'));self.events.put(('done',(1,kind)))
        threading.Thread(target=worker,daemon=True).start()
    def pause(self):
        if not self.busy or self.task_kind!='prepare':return
        if getattr(self,'active_work',None):
            (self.active_work/'pause-request').write_text('pause',encoding='ascii');self.pause_button.configure(state='disabled');self.status.set('等待当前页完成后暂停；再次识别可继续。')

    def poll(self):
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind=='log':
                    self.log.configure(state='normal');self.log.insert('end',value);self.log.see('end');self.log.configure(state='disabled')
                    if value.startswith('GROUP_WORK='):
                        self.active_work=Path(value.strip().split('=',1)[1]);self.pause_button.configure(state='normal' if self.busy and self.task_kind=='prepare' else 'disabled')
                    if value.startswith('GROUP_PLAN='):self.ready_path=value.strip().split('=',1)[1]
                    if value.startswith('GROUP_EXPORT='):self.result_folder=Path(value.strip().split('=',1)[1])
                else:
                    code,task=value;self.busy=False
                    for widget in self.controls+self.entries:widget.configure(state='normal')
                    self.mode_box.configure(state='readonly');self.pause_button.configure(state='disabled')
                    if code==0:
                        if task=='prepare':
                            try:self.load_project(self.ready_path)
                            except Exception as exc:messagebox.showerror('载入分组失败',str(exc))
                        else:self.status.set('已完成合并导出，各车PDF已分文件夹存放；请打开导出目录。')
                    else:self.status.set('已暂停，可再次识别继续。' if code==2 else '处理失败，请查看下方错误；原PDF未修改。')
        except queue.Empty:pass
        self.root.after(100,self.poll)
    def open_results(self):
        folder=self.result_folder or (self.plan_path.parent if self.plan_path else ROOT/'out');folder.mkdir(exist_ok=True,parents=True);self.open_file(folder)
    def demo(self):
        if self.busy:return
        if not self.set_pdf(ROOT/'examples/multipage/混合科目20加15页扫描示例.pdf'):return
        self.mode.set(next(k for k,v in MODES.items() if v=='mixed'));self.status.set('示例前20页一份，后15页一份；点击识别生成分组，再逐组确认并导出。')
    def close(self):
        if self.busy:messagebox.showinfo('正在处理','请先暂停识别并等待当前页完成，或等待导出结束后关闭。');return
        if self.plan and not self.save_draft():return
        self.root.destroy()

def main():
    lock=InstanceLock(ROOT/'.record-group-window.lock')
    if not lock.acquire():
        if os.name=='nt':
            import ctypes
            window=ctypes.windll.user32.FindWindowW(None,'多页试验记录归档 V1.6.5')
            if window:ctypes.windll.user32.ShowWindow(window,9);ctypes.windll.user32.SetForegroundWindow(window)
        return 0
    try:
        root=tk.Tk();RecordGroupWindow(root);root.mainloop();return 0
    except Exception:
        import traceback
        (ROOT/'logs').mkdir(exist_ok=True)
        (ROOT/'logs/record-groups-startup.log').write_text(traceback.format_exc(),encoding='utf-8')
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'多页归档窗口启动失败，请查看logs目录中的record-groups-startup.log。','启动失败',16)
        return 1
    finally:lock.release()
if __name__=='__main__':raise SystemExit(main())
