"""Shaoxing transport: bind a recent sealed list, one public article and one PDF.
Never store a resolved download address in a task, index, receipt or diagnostic.
The initial identity can be incomplete. It is never itself a filing credential.
"""


def _filing_name(value):
    name=re.sub('[《》“”]','',_discovery_clean(value or ''))
    # Treat a wrapper as a possible duplicate, never as proof of equivalence.
    return re.sub(r'^(?:绍兴市(?:人民政府(?:办公室)?|交通运输局))?关于印发(.+?)的通知$',r'\1',name)


def _filing_match(item,other):
    for key in ('详情链接','原文链接'):
        if other.get(key) and other[key] in (item.get('详情链接'),item.get('原文链接')):return True
    if item.get('标题') and _filing_name(item['标题'])==_filing_name(other.get('标题')):return True
    if item.get('摘要值') and item['摘要值']==other.get('摘要值'):return True
    try:
        number=_policy_number(item['本件文号'])
        return bool(number) and number==_policy_number(other['本件文号'])
    except (ValueError,TypeError,KeyError):return False


def _filing_mode(item,local,registered):
    if any(_filing_match(item,r) for r in registered):return 'CITY_INDEXED'
    hits=[r for r in local if _filing_match(item,r)]
    if not hits:return 'CITY_NEW'
    if len(hits)==1:
        r=hits[0]
        if (r.get('公开归档') is True and r.get('发文地区')==_municipal_table and
            _filing_name(item['标题'])==_filing_name(r['标题']) and
            re.search('公报|汇编|合刊|合订本|gazette',str(r.get('原件定位'))+Path(str(r.get('原件路径'))).name,re.I)
            and not any(_filing_match(r,x) for x in registered)):
            if item.get('本件文号'):
                try:
                    if _policy_number(item['本件文号'])!=_policy_number(r['本件文号']):return 'CITY_CONFLICT'
                except (ValueError,KeyError,TypeError):return 'CITY_CONFLICT'
            return 'CITY_SUPPLEMENT'
    return 'CITY_LOCAL'


def _filing_inventory(folder,m,remote):
    return (read(_guard_path(folder/'results.json'))['文件版本']+_newdoc_rows(m),
            list(remote['索引'].values()))


def _filing_choices(folder,remote,plan,data,visible,proof,m):
    rows,audit=_city_members(data,_city_transport,visible)
    local,registered=_filing_inventory(folder,m,remote)
    history=read(_guard_path(folder/'续查/任务进度.json'))['尝试记录']
    seen=set()
    for group in history.values():
        for visit in group:
            nonce=visit.get('采集号','')
            if not isinstance(nonce,str) or not re.fullmatch('[0-9a-f]{32}',nonce):continue
            path=folder/(_city_log(folder,nonce)+'过程.json')
            if path.exists():
                log=read(_evidencecare_path(path))
                if log.get('栏目交接',{}).get('栏目封签')==proof['栏目封签']:
                    seen.add(log.get('详情'))
    names=Counter(_filing_name(x['标题']) for x in rows if x['状态']=='候选')
    inv=_fp([plan,local,sorted(remote['索引'].items())])
    for item in rows:
        if item['状态']!='候选':continue
        url=item['详情链接']
        if not re.fullmatch(_issued_page_re,url):code='CITY_HOST'
        elif item['公布'] and not plan['开始']<=item['公布']<=plan['基准日']:code='CITY_DATE'
        elif url in seen:code='CITY_VISITED'
        elif names[_filing_name(item['标题'])]!=1:code='CITY_CONFLICT'
        elif '绍兴市' not in item['标题'] or re.search(_issued_exclude,item['标题']):code='CITY_TYPE'
        else:code=_filing_mode(item,local,registered)
        item.update(代码=code,状态={'CITY_NEW':'待核新件','CITY_SUPPLEMENT':'仅补查独立原件'}.get(code,'跳过'))
        if code in ('CITY_NEW','CITY_SUPPLEMENT'):
            item['目标号']=_fp(['column-1',inv,proof,item])
    queue=sorted((r for r in rows if '目标号' in r),
                 key=lambda x:(x['代码']=='CITY_NEW',x['公布']),reverse=True)
    return dict(栏目交接=proof,本栏核对=audit,明细=rows,统计=dict(Counter(x['代码'] for x in rows)),
                待查数=sum(r['代码']=='CITY_NEW' for r in queue),
                补件待核数=sum(r['代码']=='CITY_SUPPLEMENT' for r in queue),
                首选目标号=queue[0]['目标号'] if queue else '',已联网=False,仅供预筛=True,
                末页确认=False,允许签发=False,允许上传=False)


def _filing_screen(a,folder,remote):
    _board_check(not a.input and not a.sha256,'CITY_HANDOFF 交接目录不可混用散件')
    data,visible,proof=_handoff_open(a.handoff,a.entry)
    return _filing_choices(folder,remote,read(_guard_path(folder/'plan.json')),data,visible,proof,{})


def _filing_pre(info,nonce,page,proof,selected,digest,url):
    return dict(协议='column-1',采集号=nonce,详情链接=page,原文链接=page,详情摘要=digest,
                发文地区=_municipal_table,标题=info['标题'],制发机关=info['制发机关'],本件文号=info['本件文号'],
                公布=info['公布'],待核=info['待核'],栏目封签=proof['栏目封签'],目标号=selected['目标号'],
                仅补查=selected['代码']=='CITY_SUPPLEMENT',附件定位摘要=_fp(url))


def _filing_pending(binding,item):
    root,_=_collab_home(readonly=True)
    team=_fp([binding['空间标识'],binding['根目录标识']])
    # An unresolved local send cannot be ruled out by a title-only lookup.
    if not item['本件文号'] or not item['制发机关']:
        return any(root.glob('pending-'+team+'-*.json'))
    return _guard_path(root/('pending-'+team+'-'+policy_key(item)+'.json')).exists()


def _filing_scout(a,folder,binding,m,slot,remote,plan,guard):
    check=_board_check
    check(a.live and a.handoff and a.target_key and a.allow_public_file and
          not (a.allow_gateway or a.node or a.core or a.chromium) and a.entry==_city_transport
          and _city_entry(a.entry) in m['来源主机'],'CITY_SCOPE 需要交通局交接目录、目标号及单件公开链接授权')
    data,visible,proof=_handoff_open(a.handoff,a.entry)
    screen=_filing_choices(folder,remote,plan,data,visible,proof,m)
    targets=[x for x in screen['明细'] if x.get('目标号')==a.target_key]
    check(len(targets)==1 and a.supplement_only==(targets[0]['代码']=='CITY_SUPPLEMENT'),
          'CITY_TARGET 目标、范围或库存变化，先复核预筛，禁止改取其他文件')
    selected=targets[0]
    nonce=slot['采集号']
    mark=_city_mark(m,nonce)
    base=_city_log(folder,nonce)
    dst=_collect_path(folder/base)
    check(not dst.exists() and not mark.exists() and not _newdoc_fetchmark(m,nonce).exists(),
          '本票已有取数或中断记录，禁止重复请求')
    page=selected['详情链接']
    guard()
    dst.mkdir(mode=0o700,parents=True,exist_ok=False)
    write(mark,dict(采集号=nonce,栏目=a.entry,绑定=_fp(slot),目标号=a.target_key,栏目封签=proof['栏目封签'],
                    仅补查=a.supplement_only))
    check(_real_store(dst/'column.html',data)==proof['栏目摘要'],'CITY_BYTES 栏目摘要变化')
    ctx=dict(栏目=a.entry,栏目交接=proof,选定=selected,统计=screen['统计'],文件={base+'column.html':proof['栏目摘要']},
             详情=page,详情路径=base+'detail.html',访问=[],末页确认=False)
    def finish(code):
        ctx['代码']=code
        _city_seal(folder,m,nonce,ctx)
        if code!='CITY_FETCHED':return _city_visit(folder,slot,ctx,code)
        dl=ctx['下载']
        return dict(代码=code,已取得原件=True,原件路径=dl['原件路径'],摘要值=dl['摘要值'],大小=dl['大小'],
                    标题=selected['标题'],目标号=a.target_key,仅补查=a.supplement_only,待核=ctx['预查']['待核'],
                    允许上传=False,末页确认=False,下一步='cycle qualify')
    guard()
    detail=_real_get(page,dst/'detail.html')
    ctx['访问'].append(detail)
    ctx['最近响应']=detail
    if detail.get('摘要'):ctx['文件'][ctx['详情路径']]=detail['摘要']
    if detail['状态']!='OK':return finish(detail['状态'])
    if detail['响应字节']>4*1024**2:return finish('CITY_SIZE')
    if detail['类型'] not in ('text/html','application/xhtml+xml') or detail.get('Retry-After') or detail.get('等待值异常'):
        return finish('CITY_REVIEW')
    try:
        raw,_=_discovery_read(folder,ctx['详情路径'],detail['摘要'],False)
        identity=_issuer_page(raw,page,selected['标题'])
        day=identity['公布']
        check(plan['开始']<=day<=plan['基准日'] and selected['公布'] in ('',day),'CITY_DATE 栏目与详情日期冲突')
        url=_issued_link(raw,page,selected['标题'])
        pre=_filing_pre(identity,nonce,page,proof,selected,detail['摘要'],url)
        mode=_filing_mode(pre,*_filing_inventory(folder,m,remote))
        check(mode==selected['代码'] and not _filing_pending(binding,pre),'CITY_EXISTING 详情与既有资料有冲突')
    except ValueError as exc:return finish(_city_error(exc))
    ctx['预查']=pre
    guard()
    _newdoc_precheck(m,pre,install=True)
    result=_acq_transfer(folder,m,nonce,pre,detail['摘要'],
                         lambda path:_issued_fetch(raw,page,selected['标题'],path))
    ctx['下载']=result
    note=result['下载核对']
    ctx['最近响应']=note
    ctx['访问'].append(note)
    if not result['已取得原件']:return finish('FORMAT' if note['状态']=='OK' else note['状态'])
    return finish('CITY_FETCHED')


def _filing_recheck(folder,m,attempt,packet):
    """Equal public URLs are allowed only with a bound pre-download claim and a separate original."""
    nonce=attempt['采集号']
    ctx=_city_read(folder,m,nonce)
    mark=read(_evidencecare_path(_city_mark(m,nonce)))
    selected=ctx['选定']
    proof=ctx['栏目交接']
    page=packet['详情链接']
    check=_board_check
    reason='CITY_TRACE 专项交接、预查与取件凭据不符'
    check(ctx['代码']=='CITY_FETCHED' and ctx['栏目']==_city_transport and
          mark['仅补查'] is False and selected['代码']=='CITY_NEW' and mark['目标号']==selected['目标号'] and
          mark['栏目封签']==proof['栏目封签'] and proof['栏目摘要']==ctx['文件'][_city_log(folder,nonce)+'column.html'] and
          page==packet['原文链接']==selected['详情链接']==ctx['详情'] and selected['标题']==packet['标题'] and
          _closure_fetch(folder,m,nonce)=='已取件' and ctx['访问'][0]['HTTP']==200 and
          ctx['访问'][0]['摘要']==packet['详情摘要'] and ctx['访问'][1]==ctx['下载']['下载核对'] and
          ctx['下载']['摘要值']==packet['摘要值'],reason)
    raw,_=_discovery_read(folder,packet['详情路径'],packet['详情摘要'],False)
    info=_issuer_page(raw,page,packet['标题'])
    url=_issued_link(raw,page,packet['标题'])
    expected=_filing_pre(info,nonce,page,proof,selected,packet['详情摘要'],url)
    check(expected==ctx['预查'],reason)
    return expected


def _filing_selftest():
    title='绍兴市低空经济虚构试验管理办法'
    row=dict(标题=title,发文地区=_municipal_table,原件定位='政府公报第八期',公开归档=True,本件文号='绍政办发〔2026〕991号')
    probe=dict(标题=title)
    wrapped=dict(标题='绍兴市人民政府办公室关于印发《'+title+'》的通知')
    modes=[_filing_mode(probe,local,team) for local,team in (([],[]),([row],[]),([],[wrapped]),([wrapped],[]))]
    _board_check(modes==['CITY_NEW','CITY_SUPPLEMENT','CITY_INDEXED','CITY_LOCAL'],'预筛分流异常')
    return dict(离线通过=True,虚构示例=True,分流=modes,已联网=False,允许上传=False,总表已更改=False)
