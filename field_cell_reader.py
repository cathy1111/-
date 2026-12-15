"""Locate metadata cells using printed labels and table lines, not page-specific coordinates."""
import re
import cv2
import numpy as np
from PIL import Image
LABELS={'date':re.compile(r'试验时间|试验日期|测试日期|检查时间|检查日期|^日期(?=[:：0-9]|$)'),
        'place':re.compile(r'试验地点|测试地点|检查地点|^地点(?=[:：\u4e00-\u9fff]|$)'),
        'vehicle':re.compile(r'试验车号|车辆编号|样车编号|样车号|车号|检查车辆|检查车号')}

def deskew(image,full=False):
    factor=1 if full else min(1,1000/max(image.shape[:2]))
    sample=cv2.resize(image,(round(image.shape[1]*factor),round(image.shape[0]*factor)),interpolation=cv2.INTER_AREA) if factor<1 else image
    gray=cv2.cvtColor(sample,cv2.COLOR_RGB2GRAY)
    bw=cv2.threshold(gray,0,255,cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)[1]
    lines=cv2.HoughLinesP(bw,1,np.pi/1800,threshold=100,minLineLength=sample.shape[1]*.3,maxLineGap=20)
    angles=[]
    if lines is not None:
        for x1,y1,x2,y2 in lines[:,0]:
            angle=np.degrees(np.arctan2(y2-y1,x2-x1))
            if abs(angle)<4:angles.append(angle)
    if not angles:return image
    angle=float(np.median(angles))
    if abs(angle)<.08:return image
    h,w=image.shape[:2];matrix=cv2.getRotationMatrix2D((w/2,h/2),angle,1)
    return cv2.warpAffine(image,matrix,(w,h),flags=cv2.INTER_CUBIC,borderValue=(255,255,255))

def grids(image):
    gray=cv2.cvtColor(image,cv2.COLOR_RGB2GRAY)
    bw=cv2.threshold(gray,0,255,cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)[1]
    h,w=bw.shape
    horizontal=cv2.morphologyEx(bw,cv2.MORPH_OPEN,np.ones((1,max(30,w//18)),np.uint8))
    vertical=cv2.morphologyEx(bw,cv2.MORPH_OPEN,np.ones((max(25,h//60),1),np.uint8))
    return horizontal,vertical

def peaks(values,threshold):
    indices=np.where(values>threshold)[0]
    if not len(indices):return []
    groups=np.split(indices,np.where(np.diff(indices)>3)[0]+1)
    return [int(np.mean(group)) for group in groups]

def value_cell(image,box,horizontal,vertical):
    x0,y0,x1,y1=box;h=max(y1-y0,10);cy=(y0+y1)/2
    band=vertical[max(0,int(cy-h*.3)):min(len(vertical),int(cy+h*.3)+1)]
    xs=peaks((band>0).mean(axis=0),.55) if len(band) else []
    # The first vertical border after the printed label's left edge is its cell's right edge.
    right_edges=[x for x in xs if x>x0+3]
    if len(right_edges)<2:return None
    left,right=right_edges[:2]
    if left>x1+h*3 or right-left<h*1.5:return None
    band=horizontal[:,left+3:right-3]
    ys=peaks((band>0).mean(axis=1),.5) if band.shape[1] else []
    top=max([y for y in ys if y<cy],default=max(0,int(y0-h*.5)))
    bottom=min([y for y in ys if y>cy],default=min(len(image),int(y1+h*.5)))
    if bottom-top>h*6:return None
    top=max(0,top+2);bottom=min(len(image),bottom+max(3,int(h*.18)))
    left+=3;right-=3
    if right<=left or bottom<=top:return None
    crop=image[top:bottom,left:right].copy()
    mask=cv2.bitwise_or(horizontal[top:bottom,left:right],vertical[top:bottom,left:right])
    cleaned=cv2.inpaint(crop,cv2.dilate(mask,np.ones((3,3),np.uint8)),2,cv2.INPAINT_TELEA)
    return crop,cleaned,(left,top,right,bottom)
