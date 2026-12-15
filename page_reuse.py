"""Exact reuse: identical PDF rendering inputs or pixel proof, never visual similarity."""
import hashlib,time

def eligible(page):
    if page.rotation or page.first_annot is not None or page.get_text().strip() or page.get_drawings():return None
    images=page.get_images(full=True)
    if len(images)!=1 or images[0][1]:return None
    xref=images[0][0];rects=page.get_image_rects(xref)
    if len(rects)!=1 or (rects[0]&page.rect).get_area()<page.rect.get_area()*.9:return None
    return xref

def rendering_inputs(page,xref=None):
    doc=page.parent;node=page.xref;seen=set();resource=None
    for _ in range(24):
        if node in seen:return None
        seen.add(node);value=doc.xref_get_key(node,'Resources')
        if value[0]!='null':resource=value;break
        parent=doc.xref_get_key(node,'Parent')
        if parent[0]!='xref':return None
        node=int(parent[1].split()[0])
    if resource is None:return None
    # Same references mean same immutable objects within this open document.
    attributes=tuple(sorted((k,doc.xref_get_key(page.xref,k)) for k in doc.xref_get_keys(page.xref) if k not in ['Type','Parent','Resources','Contents']))
    return (xref,page.rotation,tuple(page.get_contents()),resource,attributes,tuple(page.rect),tuple(page.cropbox),tuple(page.mediabox),tuple(page.transformation_matrix))

def plan(doc,count,enabled=True,stats=None):
    from parallel_scan import exact_key
    stats={} if stats is None else stats
    started=time.perf_counter();proofs={};raw_hashes={};buckets={};pixels={};sources=[]
    stats.update(exact_input_reuse=0,pixel_proof_reuse=0,pages_rendered_for_reuse=0)
    def pixel(i):
        if i not in pixels:
            pixels[i]=exact_key(doc[i],raw_hashes);stats['pages_rendered_for_reuse']+=1
        return pixels[i]
    for i in range(count):
        if i%25==0:print('扫描图复用检查：'+str(i+1)+'/'+str(count)+'页…',flush=True)
        page=doc[i]
        proof=rendering_inputs(page) if enabled else None
        if proof is not None and proof in proofs:
            sources.append(proofs[proof]);stats['exact_input_reuse']+=1;continue
        xref=eligible(page) if enabled else None
        if xref is None:sources.append(i);continue
        if xref not in raw_hashes:raw_hashes[xref]=hashlib.sha256(doc.extract_image(xref)['image']).digest()
        bucket=raw_hashes[xref];candidates=buckets.setdefault(bucket,[]);source=i
        if candidates:
            current=pixel(i)
            for other in candidates:
                if current is not None and current==pixel(other):source=other;stats['pixel_proof_reuse']+=1;break
        if source==i:candidates.append(i)
        if proof is not None:proofs[proof]=source
        sources.append(source)
    stats['planning_seconds']=round(time.perf_counter()-started,3)
    return sources
