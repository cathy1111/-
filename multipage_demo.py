"""Generate scanned, unnumbered continuation examples; never official trial data."""
from pathlib import Path
import fitz

def generate(root):
    folder=Path(root)/'examples/multipage';folder.mkdir(exist_ok=True,parents=True)
    mixed=folder/'混合科目20加15页扫描示例.pdf';whole=folder/'单科目20页扫描示例.pdf'
    with fitz.open() as records:
        for index in range(35):
            with fitz.open() as source:
                page=source.new_page(width=595,height=842)
                page.insert_text((40,32),'软件生成演示资料 - 非真实试验数据',fontname='china-s',fontsize=12,color=(.65,0,0))
                if index in [0,20]:
                    title='加速性能试验记录表' if index==0 else '外部尺寸与几何特性参数测定记录表'
                    page.insert_text((65,85),title,fontname='china-s',fontsize=17 if index==0 else 14)
                    page.draw_rect(fitz.Rect(35,110,560,215));page.draw_line(fitz.Point(35,145),fitz.Point(560,145));page.draw_line(fitz.Point(35,180),fitz.Point(560,180))
                    page.insert_text((45,134),'试验时间：2026年7月'+('23日' if index==0 else '24日'),fontname='china-s',fontsize=13)
                    page.insert_text((320,134),'试验地点：河北官厅',fontname='china-s',fontsize=13)
                    page.insert_text((45,169),'车辆条件  车号：'+('A204' if index==0 else 'E202'),fontname='china-s',fontsize=13)
                    page.insert_text((320,169),'里程：100 km',fontname='china-s',fontsize=13)
                    page.insert_text((45,204),'天气：晴  温度：25 C  湿度：60%',fontname='china-s',fontsize=12)
                else:page.insert_text((45,85),'测量数据',fontname='china-s',fontsize=18)
                page.insert_text((45,270),'数据项       测量值A       测量值B',fontname='china-s',fontsize=13)
                for row in range(8):
                    page.insert_text((50,310+row*42),f'{row+1}                 {10+index+row:.1f}              {20+index+row:.1f}',fontsize=12)
                png=page.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False).tobytes('png');target=records.new_page(width=595,height=842);target.insert_image(target.rect,stream=png)
        records.set_metadata({'title':'多页记录扫描演示（非真实资料）','subject':'EXAMPLE_MULTIPAGE_RECORDS'})
        records.save(str(mixed),deflate=True)
        with fitz.open() as single:
            single.insert_pdf(records,from_page=0,to_page=19);single.set_metadata({'title':'单科目20页扫描演示（示例）','subject':'EXAMPLE_MULTIPAGE_RECORDS'});single.save(str(whole),deflate=True)
    (folder/'使用示例.txt').write_text('全部是软件生成的演示资料，不是真实大纲或试验数据。\n单科目20页扫描示例：选择“整个PDF只有一个科目”，首页识别后确认1～20页并导出。\n混合科目20加15页扫描示例：选择“PDF含多个科目”，预期建议1～20页与21～35页；查看并确认两组，合并导出20页和15页的两份PDF。\n续页不设置第几页/共几页标记。没有标识时分界建议不能当作自动判定，真实资料需要人工核对。\n',encoding='utf-8-sig')
    return whole,mixed
if __name__=='__main__':generate(Path(__file__).resolve().parent)
