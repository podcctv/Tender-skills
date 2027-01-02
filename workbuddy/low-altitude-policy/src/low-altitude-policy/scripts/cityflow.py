"""One bounded Shaoxing municipal discovery per ticket. No cloud writer or upload privilege."""
_city_transport='https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/index.html'
_city_flags='逐页可读 独立主件 文号归属 无敏感信息 允许公开 效力已核'.split()


def _city_entry(url):
    u=urlsplit(_real_url(url))
    _board_check(url==_city_transport or (u.netloc=='www.sx.gov.cn' and
                 re.fullmatch(r'/(?:sxszwgk|col)/[a-zA-Z0-9_/-]+/index\.html',u.path) and not u.query),
                 'CITY_ENTRY 仅允许绍兴交通局低空栏目或已核准的市政府公开栏目首页')
    return u.netloc


def _city_members(data,url,visible=None):
    rows=_municipal_list(data,url)
    info=_column_audit(url,data,visible)
    if info:
        allowed={'https://jtj.sx.gov.cn'+x['路径'] for x in info['明细'] if x['状态']=='本栏文章'}
        if visible is not None:
            allowed.intersection_update(x['链接'] for x in visible if x['标题'].strip())
        for x in rows:
            if x['状态']=='候选' and x['详情链接'] not in allowed:
                x.update(状态='隔离',代码='CITY_MEMBERSHIP')
    return rows,info


def _city_shortlist(a):
    """Carry a local response forward as a lead, never as a live observation."""
    p=_evidencecare_path(_collect_path(a.input))
    check=_board_check
    check(0<p.stat().st_size<=8*1024**2,'CITY_SIZE 核对页面大小')
    data=p.read_bytes()
    check(hashlib.sha256(data).hexdigest()==a.sha256,'CITY_BYTES 本地摘要与留存不符')
    detail=a.kind=='详情'
    result=dict(已联网=False,允许上传=False,已登记=False,末页确认=False,总表已更改=False)
    if not detail:
        rows,result['本栏核对']=_city_members(data,a.page)
        return dict(result,候选数=sum(x['状态']=='候选' for x in rows),明细=rows,仅为线索=True)
    try:info=_municipal_detail(data,a.page)
    except ValueError as exc:return dict(result,状态='隔离',代码=_city_error(exc))
    info['页面效力']=info.pop('状态')
    return dict(result,状态='仅核到详情',网关='/document/download?' in info['原文链接'],
                **{k:v for k,v in info.items() if not k.endswith('链接')})


def _city_error(exc):
    match=re.match(r'(?:NEW|CITY)_[A-Z_]+(?= |$)',str(exc))
    return match[0] if match else 'PARSE'


def _city_mark(m,nonce):
    return _newdoc_fetchmark(m,nonce).with_suffix('.city.json')


def _city_log(folder,nonce):
    return 'evidence/city-'+nonce+'/'


def _city_seal(folder,m,nonce,ctx):
    name=_city_log(folder,nonce)+'过程.json'
    _solo_file(folder,name,ctx)
    mark=_city_mark(m,nonce)
    _solo_file(mark.parent,mark.with_suffix('.done.json').name,dict(核对=_fp([read(mark),ctx])))


def _city_read(folder,m,nonce):
    mark=_city_mark(m,nonce)
    req=read(_evidencecare_path(mark))
    ctx=read(_evidencecare_path(folder/(_city_log(folder,nonce)+'过程.json')))
    _board_check(req['采集号']==nonce and req['栏目']==ctx['栏目'] and
                 read(_evidencecare_path(mark.with_suffix('.done.json')))==dict(核对=_fp([req,ctx])),
                 'CITY_TRACE 原票、采集号或取数记录变化')
    for k,v in ctx['文件'].items():
        _board_check(file_facts(folder,k)['摘要值']==v,'CITY_BYTES 栏目或详情证据变化')
    return ctx


def _city_recheck(folder,m,attempt,packet):
    """Revalidate on record, permit, receipt, verification and historical export."""
    n=attempt['采集号']
    mark=_city_mark(m,n)
    if not (mark.exists() or (folder/_city_log(folder,n)).exists() or '/document/download?' in packet['原文链接']):return
    ctx=_city_read(folder,m,n)
    check=_board_check
    check(ctx['代码']=='CITY_FETCHED' and packet['详情链接']==ctx['详情'] and
          packet['详情路径']==ctx['详情路径'] and packet['详情摘要']==ctx['文件'][ctx['详情路径']],
          'CITY_TRACE 详情或下载未对应本票')
    rec=read(_evidencecare_path(mark.with_suffix('.approved.json')))
    check(rec['材料']==_fp(packet) and rec['取数']==_fp(ctx),'CITY_REVIEW 非本票已核材料')
    raw,_=_discovery_read(folder,packet['原件路径'],packet['摘要值'],True)
    _pdfproof_check(raw,packet['逐页文本'],rec['凭据'])


def _city_visit(folder,slot,ctx,code,*,ok=False):
    nonce=slot['采集号']
    status=ctx.get('最近响应',{})
    url=ctx.get('主件',ctx.get('详情',ctx['栏目'])) if not ok else ctx['详情']
    note={
        'CITY_SUPPLEMENT':'本地汇编另有独立件线索，仅留私有材料，复核修订关系和附件范围',
        'CITY_HEADER':'核对独立原件首页红头、本件文号及标题',
        'CITY_LABEL':'核对详情页可见标注和日期，防止误读导航或下载标题',
        'CITY_UNCONFIRMED':'未核准公开归档，保留本票私有材料',
        'CITY_MEMBERSHIP':'检查栏目文章路径与可见条目交集，导航或空壳不能证明无新增',
        'CITY_REVIEW':'本页只有隔离或未授权线索，按私有清单复核，不扩大主机',
        'CITY_NONE':'核查其他获准栏目或历史期次，不认定末页',
        'CITY_NUMBER':'另查原发机关本件文号，不从引用或文件名推断',
        'CITY_VALIDITY':'另核效力标注和清理记录',
        'CITY_HOST':'另核来源主机，不跟随跳转',
        'CITY_EXISTING':'对照本地、索引与来源版本，禁止重复下载',
        'CITY_GATEWAY_PRIVATE':'链接不能直接用于总表，保留原入口待复核',
        'CITY_GATEWAY':'需要单件公开下载网关授权',
        'CITY_FETCHED':'核实归档与索引回读',
        'CITY_LINK':'核实主件链接与附件归属',
        'CITY_DATE':'复核日期、时限与基准日',
        'NEW_PRIVACY':'疑含隐私或受限字段，保持隔离',
        'NEW_CONTAINER':'核清附件或汇编身份，不以整本归档'
    }.get(code,_acq_failure(code))
    outcome='进展' if ok else '无新增' if code=='CITY_NONE' else '受阻'
    rel=ctx['详情路径'] if ok else _city_log(folder,nonce)+'过程.json'
    row=dict(编号=slot['编号'],子任务号=slot['子任务号'],方法='政府公开栏目',结果=outcome,
             网址=url,证据=rel,原因='本级公开栏目核对 '+code,下一步=note)
    if ok:row['HTTP状态']=200
    else:
        if type(status.get('HTTP')) is int and 100<=status['HTTP']<600:row['HTTP状态']=status['HTTP']
        if status.get('Retry-After'):row['Retry-After']=status['Retry-After']
    feed=dict(范围号=slot['范围号'],采集号=nonce,记录=[row])
    path=_solo_file(folder,'logs/city-visit-'+_fp(feed)+'.json',feed)
    return dict(代码=code,结果=outcome,尝试输入=path,下一步=note,已取得原件=ctx['代码']=='CITY_FETCHED',
                允许上传=False,末页确认=False,候选统计=ctx.get('统计',{}))


def _city_vote(folder,slot,m,remote,plan,source,url,visible=None):
    rows,_=_city_members(source,url,visible)
    library=read(_guard_path(folder/'results.json'))['文件版本']+_newdoc_rows(m)+list(remote['索引'].values())
    def norm(t):return re.sub(r'[《》“”]','',_discovery_clean(t or ''))
    registered={norm(x.get('标题')) for x in library}
    urls={x.get('详情链接') for x in library}
    before=read(_guard_path(folder/'续查/任务进度.json'))['尝试记录']
    attempted=set()
    for key,start in m['起始次数'].items():
        for v in before.get(key,[])[start:]:
            attempted.add(v.get('网址'))
            n=v.get('采集号','')
            if re.fullmatch('[0-9a-f]{32}',n) and _city_mark(m,n).exists():
                prior=_city_read(folder,m,n)
                attempted.add(prior.get('详情'))
    picked=[]
    for x in rows:
        if x['状态']!='候选':continue
        link=x['详情链接']
        if urlsplit(link).netloc not in m['来源主机']:code='CITY_HOST'
        elif link in urls or norm(x['标题']) in registered:code='CITY_EXISTING'
        elif link in attempted:code='CITY_VISITED'
        elif x['公布'] and not plan['开始']<=x['公布']<=plan['基准日']:code='CITY_DATE'
        else:
            picked.append(x)
            continue
        x.update(代码=code,状态='跳过')
    picked.sort(key=lambda x:x['公布'],reverse=True)
    return rows,picked


def _city_scout(a,folder,binding,job,order,rows,m,slot,lease,remote,plan,guard):
    check=_board_check
    entry=a.entry
    host=_city_entry(entry)
    check(a.live and host in m['来源主机'],'CITY_HOST 来源不在本指令授权内')
    tools=(a.node,a.core,a.chromium)
    check(not any(tools) or all(tools),'请同时提供三项内置浏览器绝对路径')
    nonce=slot['采集号']
    base=_city_log(folder,nonce)
    dst=_collect_path(folder/base)
    mark=_city_mark(m,nonce)
    check(not dst.exists() and not mark.exists() and not _newdoc_fetchmark(m,nonce).exists(),
          '本票已有取数或中断记录，禁止重复请求')
    guard()
    write(mark,dict(采集号=nonce,栏目=entry,绑定=_fp(slot),网关=a.allow_gateway))
    dst.mkdir(mode=0o700,parents=True,exist_ok=False)
    ctx=dict(栏目=entry,文件={},访问=[],末页确认=False)
    def finish(code):
        ctx['代码']=code
        _city_seal(folder,m,nonce,ctx)
        if code!='CITY_FETCHED':return _city_visit(folder,slot,ctx,code)
        return dict(代码=code,已取得原件=True,允许上传=False,末页确认=False,候选统计=ctx['统计'],
                    摘要值=ctx['下载']['摘要值'],原件路径=ctx['下载']['原件路径'],下一步='cycle qualify')
    def get(url,name):
        guard()
        res=_real_get(url,dst/name)
        ctx['最近响应']=res
        ctx['访问'].append(res)
        if res.get('摘要'):ctx['文件'][base+name]=res['摘要']
        if res['状态']!='OK':return None,res['状态']
        if res['类型'] not in ('text/html','application/xhtml+xml',''):return None,'FORMAT'
        raw=(dst/name).read_bytes()
        check(hashlib.sha256(raw).hexdigest()==res['摘要'],'CITY_BYTES 原始响应变化')
        return raw,'OK'
    raw,code=get(entry,'column.html')
    if raw is None:return finish(code)
    visible=None
    try:
        view=_acq_scan(raw,entry,dict(kind='栏目',keyword='低空'))
        result=_acq_column(view,entry,raw)['结果']
    except (ValueError,UnicodeError):return finish('PARSE')
    if result in ('CHALLENGE','REDIRECT'):return finish(result)
    if result=='DYNAMIC':
        if not all(tools):return finish(result)
        guard()
        out=dst/'render'
        res=_browser_capture(entry,out,hosts=[host],node=a.node,playwright=a.core,chromium=a.chromium)
        ctx['访问'].append(res)
        ctx['最近响应']={'HTTP':res.get('网页HTTP')}
        if res.get('Retry-After'):ctx['最近响应']['Retry-After']=res['Retry-After']
        if not res['成功'] or res.get('网页HTTP')!=200:
            return finish({403:'DENIED',429:'LIMITED',401:'DENIED'}.get(res.get('网页HTTP'),'BROWSER'))
        visible=res.get('可见条目',[])
        raw=(out/'dom.txt').read_bytes()
        check(hashlib.sha256(raw).hexdigest()==res['DOM摘要'],'CITY_BYTES 渲染证据变化')
        ctx['文件'][base+'render/dom.txt']=res['DOM摘要']
    try:
        if _acq_text(raw)[1]:return finish('CHALLENGE')
        if entry==_city_transport:
            report=_column_audit(entry,raw,visible)
            ctx['本栏核对']=report
            if not report.get('可见本栏数',report['本栏文章数']):return finish('CITY_MEMBERSHIP')
        matrix,queue=_city_vote(folder,slot,m,remote,plan,raw,entry,visible)
    except (UnicodeError,ValueError):return finish('PARSE')
    ctx.update(候选=matrix,统计=dict(Counter(x['代码'] for x in matrix)))
    if not queue:
        if not matrix:return finish('EMPTY')
        if all(x['代码'] in ('CITY_EXISTING','CITY_VISITED','CITY_DATE') for x in matrix):return finish('CITY_NONE')
        return finish('CITY_REVIEW')
    target=queue[0]
    detail=ctx['详情']=target['详情链接']
    ctx['详情路径']=base+'detail.html'
    raw,code=get(detail,'detail.html')
    if raw is None:return finish(code)
    try:
        if _acq_text(raw)[1]:return finish('CHALLENGE')
        identity=_municipal_detail(raw,detail)
    except (ValueError,UnicodeError) as exc:return finish(_city_error(exc))
    if _discovery_clean(target['标题'])!=_discovery_clean(identity['标题']):return finish('CITY_TITLE')
    if not (plan['开始']<=identity['公布']<=plan['基准日']) or (
        target['公布'] and target['公布']!=identity['公布']):return finish('CITY_DATE')
    if urlsplit(identity['原文链接']).netloc not in m['来源主机']:return finish('CITY_HOST')
    if '/document/download?' in identity['原文链接'] and not a.allow_gateway:return finish('CITY_GATEWAY')
    try:_board_text(identity['原文链接'])
    except ValueError:return finish('CITY_GATEWAY_PRIVATE')
    info={k:identity[k] for k in ('标题','本件文号','制发机关','发文地区','原文链接','详情链接')}
    info['采集号']=nonce
    guard()
    a.candidate=_solo_file(folder,'logs/city-candidate-'+nonce+'.json',info)
    verdict=_newdoc_lookup(folder,binding,job,m,slot,a.candidate,remote)
    ctx['查重']=verdict
    if not verdict['可核对主件']:return finish('CITY_EXISTING')
    a.detail=ctx['详情路径']
    a.detail_sha256=ctx['文件'][a.detail]
    guard()
    download=_acq_primary(a,folder,binding,job,order,rows,m,slot,lease)
    ctx['主件']=identity['原文链接']
    ctx['下载']=download
    response=ctx['最近响应']=download['下载核对']
    ctx['访问'].append(response)
    if not download['已取得原件']:return finish(response['状态'] if response['状态']!='OK' else 'FORMAT')
    return finish('CITY_FETCHED')


def _city_dates(info,pages):
    text=_discovery_clean(''.join(pages))
    pattern=r'((?:19|20)\d\d(?:年|[-./])\d{1,2}(?:月|[-./])\d{1,2}日?)'
    starts={_municipal_date(x) for x in re.findall(pattern+r'(?:之日)?起?(?:施行|实施|生效|试行|执行)',text)}
    if re.search(r'自(?:公布|发布)(?:之日|日)起(?:施行|实施|生效|试行|执行)',text):starts.add(info['公布'])
    ends={_municipal_date(x) for x in re.findall(r'(?:有效期至|有效期截止至|施行至|执行至)'+pattern,text)}
    _board_check(len(starts)==1 and (not info['施行'] or info['施行'] in starts) and len(ends)<=1 and
                 (not info['届满'] or info['届满'] in ends),'CITY_DATE 施行或届满日期缺失或不一致')
    start=starts.pop()
    end=next(iter(ends),'')
    _board_check(not end or end>=start,'CITY_DATE 施行晚于届满')
    return dict(info,施行=start,届满=end)


def _city_qualify(a,folder,job,m,slot,plan,guard,binding,remote):
    """Separate page inspection and public disclosure confirmation. Never download again."""
    check=_board_check
    nonce=slot['采集号']
    mark=_city_mark(m,nonce)
    check(bool(a.expect)==a.confirm_public,'须先预审，再同时给出核验号与公开核准')
    ctx=_city_read(folder,m,nonce)
    check(read(mark)['绑定']==_fp(slot),'CITY_TRACE 采集号已变化')
    if ctx['代码']!='CITY_FETCHED':
        check(not a.confirm_public,'CITY_TRACE 此票未取得主件')
        return _city_visit(folder,slot,ctx,ctx['代码'])
    check(_closure_fetch(folder,m,nonce)=='已取件','CITY_TRACE 主件取数凭据不符')
    dl=ctx['下载']
    rel=ctx['详情路径']
    source,_=_discovery_read(folder,rel,ctx['文件'][rel],False)
    raw,_=_discovery_read(folder,dl['原件路径'],dl['摘要值'],True)
    issued='栏目交接' in ctx
    hints={}
    try:
        if not issued:info=_municipal_detail(source,ctx['详情'])
        pages=_pdfproof_extract(folder,dl['原件路径'],dl['摘要值'],a.pdftotext)
        proof=_pdfproof_seal(raw,pages)
        if issued:
            selected=ctx['选定']
            hints=dict(首页线索=_issuer_hint(pages,selected['标题']),页数=len(pages),原件摘要=dl['摘要值'])
            check(selected['代码']=='CITY_NEW','CITY_SUPPLEMENT 补件仅留私有待核')
            info=_issuer_proof(source,ctx['详情'],selected['标题'],pages,plan)
            check(_filing_mode(dict(info,摘要值=dl['摘要值']),*_filing_inventory(folder,m,remote))=='CITY_NEW'
                  and dl['摘要值'] not in remote['按摘要'] and not _filing_pending(binding,info),
                  'CITY_EXISTING 已有同件或待核冲突')
        else:info=_city_dates(info,pages)
        obj=dict(info,发文层级='市级',详情路径=rel,详情摘要=ctx['文件'][rel],
                 详情状态=200,原件状态=200,原件路径=dl['原件路径'],摘要值=dl['摘要值'],大小=dl['大小'],
                 页数=len(pages),逐页文本=pages)
        if not issued:_discovery_identity(obj,job['地区'],_discovery_portal(source,obj),[_discovery_clean(x) for x in pages],plan)
    except ValueError as exc:
        if a.confirm_public:raise
        return dict(_city_visit(folder,slot,ctx,_city_error(exc)),**hints)
    ticket=_fp([slot,ctx,obj,proof])
    review=dict(核验号=ticket,核对材料=obj,逐页凭据=proof,待逐项实核=_city_flags)
    review_rel='logs/city-review-'+ticket+'.json'
    base=dict(核验号=ticket,预审材料=review_rel,代码='CITY_REVIEW',允许上传=False,末页确认=False,
              页数=len(pages),标题=obj['标题'],本件文号=obj['本件文号'],已取得原件=True)
    if not a.confirm_public:
        _solo_file(folder,review_rel,review)
        hold=_city_visit(folder,slot,ctx,'CITY_UNCONFIRMED')
        return dict(base,状态='待逐页复核和公开确认',待逐项实核=_city_flags,未确认时尝试输入=hold['尝试输入'])
    check(a.expect==ticket and read(_evidencecare_path(folder/review_rel))==review,
          'CITY_REVIEW 请核对当前原件与本票预审材料，禁止跨件确认')
    guard()
    packet=dict(obj,逐项核验=dict.fromkeys(_city_flags,True))
    visit=_city_visit(folder,slot,ctx,'CITY_FETCHED',ok=True)
    row=read(_guard_path(folder/visit['尝试输入']))['记录'][0]
    attempt=dict(row,摘要值=obj['详情摘要'],采集号=nonce)
    if issued:_filing_recheck(folder,m,attempt,packet)
    _discovery_check(folder,job,attempt,packet,'V999',issued=issued)
    _solo_file(mark.parent,mark.with_suffix('.approved.json').name,dict(取数=_fp(ctx),材料=_fp(packet),凭据=proof))
    path=_solo_file(folder,'logs/city-packet-'+_fp(packet)+'.json',packet)
    return dict(base,代码='CITY_CHECKED',状态='已核，待本票登记',新件输入=path,尝试输入=visit['尝试输入'],
                下一步='cycle record 核验后以回执的新件状态为准')


def _city_run(a,folder,binding,job,order,rows,m,slot,lease,remote):
    import time
    check=_board_check
    plan=read(_guard_path(folder/'plan.json'))
    label=slot['编号']
    check(job['地区']==_municipal_table and m['格式']=='cycle-2' and len(m['新件'])<m['新件上限']
          and label in m['起始次数'] and not remote['未登记'] and not remote['未决']
          and any(r['地区']==job['地区'] and label=='检索日志:'+r['任务号'] and r['检索组']=='Q-B02'
                  for r in plan['地区与检索组']),'CITY_SCOPE 仅限绍兴本级获批规划行动组，须有额度且无未决实物')
    root,_=_collab_home(readonly=True)
    team=_fp([binding['空间标识'],binding['根目录标识']])
    state=_board_state(rows,binding['表标识'])
    def guard():
        check(lease[1]-time.time()>120 and _cyclesearch_lease(root,team,slot['栏目区键'])==lease
              and (_board_deadline(slot['指令截止'])-_board_time()).total_seconds()>120
              and _cyclesearch_stamp(folder)==slot['输入摘要'] and
              read(_guard_path(folder/'续查/任务进度.json'))['快照号']==slot['快照号'],
              'CITY_SCOPE 余时不足、租约或断点有变化')
        _intake_context(a,binding,job,order,rows,folder,reserve=True)
        check(_auto_identity(a,inspect_only=True)==binding and
              _intake_remote(folder,a,binding,state,job,rows)==remote,
              'CITY_SCOPE 绑定或目录发生变化')
    if a.action=='scout':
        if any(getattr(a,key,None) for key in ('handoff','target_key','allow_public_file','supplement_only')):
            return _filing_scout(a,folder,binding,m,slot,remote,plan,guard)
        return _city_scout(a,folder,binding,job,order,rows,m,slot,lease,remote,plan,guard)
    return _city_qualify(a,folder,job,m,slot,plan,guard,binding,remote)


def _city_screen(a,folder,job,remote):
    _board_check(job['地区']==_municipal_table and not remote['未决'] and not remote['未登记'],
                 'CITY_SCOPE 须为绍兴本级，先对账')
    host=_city_entry(a.entry)
    if getattr(a,'handoff',None):return _filing_screen(a,folder,remote)
    _board_check(a.input and a.sha256,'缺少栏目原件及摘要或完整交接目录')
    p=_evidencecare_path(_collect_path(a.input))
    _board_check(0<p.stat().st_size<=8*1024**2,'CITY_SIZE 栏目大小异常')
    data=p.read_bytes()
    _board_check(hashlib.sha256(data).hexdigest()==a.sha256,'CITY_BYTES 栏目留存摘要不符')
    frozen=dict(来源主机=[host],起始次数={})
    matrix,queue=_city_vote(folder,None,frozen,remote,read(_guard_path(folder/'plan.json')),data,a.entry)
    return dict(统计=dict(Counter(x['代码'] for x in matrix)),待查数=len(queue),仅供预筛=True,
                本栏核对=_column_audit(a.entry,data),
                明细=matrix,已联网=False,末页确认=False,允许签发=False)


def _city_selftest():
    _municipal_selftest()
    _board_check(_city_entry(_city_transport)=='jtj.sx.gov.cn' and
                 _city_dates(dict(公布='2024-01-01',施行='',届满=''),['自2024年2月1日起施行。'])['施行']=='2024-02-01',
                 '本级来源与施行日期自检失败')
    return dict(状态='离线通过',离线通过=True,虚构演练=True,已联网=False,允许上传=False,总表已更改=False)
