"""Read-only discovery for one approved area. Never grants an upload or edits a batch."""


def _selection_gaps(folder,scope,gaps,guards):
    """Compare actual historical IDs, not just search-group labels or document names."""
    paths,hashes=set(),set()
    if not gaps:return paths,hashes
    path=folder/'续查'/'任务进度.json'
    guards[path]=_evidencecare_stat(path)
    journal=read(path)
    check=_board_check
    check(isinstance(journal,dict) and journal.get('范围号')==scope and
          isinstance(journal.get('尝试记录'),dict),'缺证记录的批次或结构不符')
    wanted={d['记录号']:d['编号'] for d in gaps}
    check(len(wanted)==len(gaps),'缺证记录重复')
    for group,visits in journal['尝试记录'].items():
        check(isinstance(visits,list),'尝试明细须为列表')
        for visit in visits:
            check(isinstance(visit,dict),'尝试明细结构不符')
            rid=visit.get('记录号')
            if rid in wanted:
                check(group==wanted.pop(rid)==visit.get('编号'),'缺证记录归属不符')
                rel,sha,_=_evidencecare_record(visit)
                paths.add(rel.casefold())
                hashes.add(sha)
    check(not wanted,'缺证记录不可定位，停止批量归档')
    return paths,hashes


def _selection_scan(folder,job,gaps,*,only=None,extra=()):
    """Index shared claims first, then check each PDF independently using the team file rules."""
    from collections import defaultdict
    check=_board_check
    folder=_evidencecare_path(folder,'dir')
    guards={folder/name:_evidencecare_stat(folder/name) for name in ('plan.json','results.json')}
    plan=read(folder/'plan.json')
    data=read(folder/'results.json')
    check(isinstance(plan,dict) and isinstance(data,dict) and
          plan.get('范围号')==data.get('范围号')==digest({k:v for k,v in plan.items() if k!='范围号'}),
          '批次范围与台账不符')
    area=job.get('地区')
    check(present(area) and area!='统筹' and isinstance(plan.get('地区与检索组'),list) and
          any(isinstance(t,dict) and t.get('地区')==area for t in plan['地区与检索组']),
          '任务地区与批次不符')
    for table in ('文件版本','附件'):
        check(isinstance(data.get(table),list) and all(isinstance(r,dict) for r in data[table]),
              '缺少主件或附件台账，或条目结构不符')
    if extra:data['文件版本']=data['文件版本']+list(extra)
    gap_paths,gap_sha=_selection_gaps(folder,plan['范围号'],gaps,guards)
    denied_sha,denied_paths=set(),set()
    by_id,by_key,by_sha=defaultdict(list),defaultdict(set),defaultdict(set)
    for table,field in (('文件版本','原件路径'),('附件','路径')):
        for r in data[table]:
            sha=str(r.get('摘要值','')).strip().lower()
            rel=_evidencecare_rel(r.get(field)) or ''
            if r.get('公开归档') is not True:
                if sha:denied_sha.add(sha)
                if rel:denied_paths.add(rel.casefold())
            if table!='文件版本':continue
            vid=r.get('版本号')
            if not isinstance(vid,str) or not re.fullmatch(r'V[0-9]{3}',vid) or vid=='V000':vid=''
            identity={k:r.get(k) for k in ('发文地区','制发机关','标题','本件文号','原文链接')}
            identity['附件标识']=''
            try:
                key=policy_key(identity)
                for text in identity.values():
                    if text:_board_text(text)
            except (ValueError,TypeError):
                key=''
            if re.fullmatch('[0-9a-f]{64}',sha):
                if key:by_key[key].add(sha)
                # A second main document using the same bytes cannot silently inherit a
                # different identity, status or evidence location from the first document.
                by_sha[sha].add((key,tuple(identity.values()) if key else (),str(r.get('状态')),
                                 str(r.get('正文')),str(r.get('原件定位'))))
            by_id[vid].append((r,rel,sha,identity,key))
    selected={}
    def screen(vid,items):
        def result(code,note,status='隔离',**details):
            return dict(版本号=vid,状态=status,代码='PDF_'+code,原因=note,**details)
        if not vid or len(items)!=1:
            return result('ID','版本号不合规或重复，不能唯一定位主件')
        r,rel,sha,identity,key=items[0]
        if r.get('发文地区')!=area:
            return result('AREA','不属于本任务发文地区','跳过')
        if rel and not rel.lower().endswith('.pdf'):
            return result('FORMAT','非独立 PDF 主件，另按原格式核验','跳过')
        if r.get('公开归档') is not True:
            return result('PERMISSION','本件未明确批准公开归档')
        if sha in denied_sha or rel.casefold() in denied_paths:
            return result('PERMISSION_CONFLICT','同摘要或同路径的资料公开许可不一致')
        if not rel.startswith('evidence/') or not re.fullmatch('[0-9a-f]{64}',sha):
            return result('EVIDENCE','缺少有效原件路径或完整登记摘要')
        if rel.casefold() in gap_paths or sha in gap_sha:
            return result('HISTORY','与历史缺证同路径或同摘要')
        if not key:
            return result('IDENTITY','本件身份或原文链接待核')
        if len(by_key[key])>1:
            return result('VERSION_CONFLICT','同一政策存在多个摘要，先核实版本')
        if len(by_sha[sha])>1:
            return result('IDENTITY_CONFLICT','同一摘要的主件身份、状态或定位冲突')
        if (r.get('状态') not in ('现行有效','部分修改','有效','已届满','已废止') or
                not present(r.get('原件定位')) or r.get('正文')!='完整'):
            return result('REVIEW','主件状态、定位或正文完整性待核')
        if any(re.search('公报|汇编|合刊|合订本|gazette',text,re.I)
               for text in (r['标题'],r['原件定位'],Path(rel).name)):
            return result('CONTAINER','疑似公报或汇编，须另核独立主件')
        if key in selected:
            return result('DUPLICATE','与合格主件同身份同摘要，仅保留一件','跳过')
        # One candidate at a time prevents a damaged, unrelated file from winning by sort order.
        try:
            path=folder/rel
            stamp=_evidencecare_stat(path)
            fingerprint=_fp(r)
            rows,skips=team_candidates(folder,{'文件版本':[r],'附件':[]})
            if len(rows)!=1 or not rows[0]['文件名'].lower().endswith('.pdf'):
                # Use only fixed public diagnostics. The lower-level error may contain a path.
                reason=skips[0]['原因'] if skips else ''
                if 'SHA-256' in reason or '证据已变更' in reason:
                    return result('HASH','主件实测摘要与台账不符，保留原件核查')
                if '大小应为' in reason:
                    return result('SIZE','主件实测字节数与台账不符')
                if 'PDF 文件头' in reason:
                    return result('CONTENT','主件 PDF 结构初核未通过')
                return result('INVALID','主件公开来源、目录或文件格式未通过核对')
            obj=rows[0]
            if obj['摘要值']!=sha or obj['大小']!=stamp[2] or _evidencecare_stat(path)!=stamp:
                return result('CHANGED','核验期间原件发生变化，须重新核对')
        except (OSError,ValueError,TypeError,RuntimeError):
            return result('FILE','原件缺失、不可读或路径异常')
        guards[path]=stamp
        selected[key]=vid
        return result('READY','主件初核通过，待团队查重和逐件许可','合格',原件=obj,身份=identity,政策键=key,依据摘要=fingerprint)
    # On a frozen approval recheck only outstanding bytes. Every row still took part
    # in permission and identity conflicts above, including attachments outside this list.
    ids=by_id.keys() if only is None else by_id.keys() & set(only)
    rows=[screen(vid,by_id[vid]) for vid in sorted(ids)]
    _evidencecare_unchanged(guards)
    return rows
