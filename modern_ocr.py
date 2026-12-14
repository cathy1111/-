"""PP-OCRv5 CPU inference from bundled ONNX files, no runtime downloading."""
import json
import os
from pathlib import Path
from rapidocr import RapidOCR,OCRVersion,ModelType
ROOT=Path(__file__).resolve().parent
class ModernOCR:
    def __init__(self):
        spec=json.loads((ROOT/'modern_engine.json').read_text(encoding='utf-8'))
        models={k:ROOT/v for k,v in spec['models'].items()}
        for path in models.values():
            if not path.is_file():raise FileNotFoundError('Bundled OCR model missing: '+str(path))
        font_dir=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
        fonts=[font_dir/'segoeui.ttf',font_dir/'arial.ttf',font_dir/'simsun.ttc',Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')]
        font=next((p for p in fonts if p.is_file()),None)
        if font is None:raise FileNotFoundError('A system TrueType font is required; no font will be downloaded.')
        self.engine=RapidOCR(params={'Global.font_path':str(font),'Det.ocr_version':OCRVersion.PPOCRV5,'Det.model_type':ModelType.MOBILE,
            'Rec.ocr_version':OCRVersion.PPOCRV5,'Rec.model_type':ModelType.SERVER,
            'Det.model_path':str(models['det']),'Cls.model_path':str(models['cls']),'Rec.model_path':str(models['rec']),
            'EngineConfig.onnxruntime.intra_op_num_threads':2,'EngineConfig.onnxruntime.inter_op_num_threads':1,
            'Global.log_level':'warning'})
    def ocr(self,arr,cls=True,det=True):
        output=self.engine(arr[:,:,::-1].copy(),use_det=det,use_cls=cls)
        texts=getattr(output,'txts',None)
        if not texts:return [[]]
        scores=output.scores
        if not det:return [[(text,float(score)) for text,score in zip(texts,scores)]]
        return [[(box.tolist(),(text,float(score))) for box,text,score in zip(output.boxes,texts,scores)]]
    def close(self):pass
