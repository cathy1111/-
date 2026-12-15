"""User-selected rule: pages with all four header fields absent continue the preceding complete header."""
def inherit_continuations(metas):
    import split_experiments as app
    head=None;previous=None;by_page={}
    fields=('experiment','vehicle','time_raw','time_code','location_raw','quality_status','vehicle_candidates','place_candidates')
    for meta in metas:
        title=app.compact_text(meta.experiment)
        has_title=bool(app.TITLE_HINT_RE.search(title))
        has_car=bool(app.parse_vehicle_value(meta.vehicle))
        has_date=bool(app.normalized_date_value(meta.time_code))
        has_place=bool(app.parse_place_value(meta.location_raw))
        complete=has_title and has_car and has_date and has_place
        empty=not any([has_title,has_car,has_date,has_place]) and not (meta.vehicle_raw or meta.location_ocr_raw or meta.quality_status=='待核对')
        saved=getattr(meta,'continuation_head',-1)
        # A saved continuation is explicitly linked to its own preceding record, never across a page gap.
        if saved>=0 and saved<meta.page_index:
            original=by_page.get(saved)
            empty=bool(original and head is original)
            complete=False
        if previous is not None and meta.page_index!=previous+1:head=None
        if empty and head is not None:
            for key in fields:setattr(meta,key,getattr(head,key))
            meta.continuation_head=head.page_index
            message='自动续页：四项首页信息缺失，沿用第'+str(head.page_index+1)+'页，并入同一PDF'
            if message not in meta.note:meta.note=';'.join(filter(None,[meta.note,message]))
        else:
            meta.continuation_head=meta.page_index
            head=meta if complete else None
        meta.group_key='AUTO_HEAD_'+str(meta.continuation_head)
        by_page[meta.page_index]=meta;previous=meta.page_index
        app.refresh_filename(meta)
    return metas
