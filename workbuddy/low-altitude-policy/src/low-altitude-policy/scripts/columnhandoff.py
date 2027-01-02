"""Read a recent sealed transport column as discovery input. No requests or permits."""


def _handoff_tree(root):
    # Inspect names before recursively reading the seal. Only the fixed acquisition
    # files belong here, not an arbitrary parent directory, links or user reports.
    basic={'seal.json','summary.json','attempts.json','plan.json','queue.json','raw'}
    names={p.name for p in root.iterdir()}
    browser='B002' in names
    _board_check(names==basic|({'B002'} if browser else set()),'目录')
    files={x for x in basic if x!='raw'}|{'raw/001.bin'}
    raw=_evidencecare_path(root/'raw','dir')
    _board_check({x.name for x in raw.iterdir()}=={'001.bin'},'响应')
    if browser:
        d=_evidencecare_path(root/'B002','dir')
        base={'response.bin','dom.txt','text.txt','候选.json','可见条目.json','结果.json'}
        names={x.name for x in d.iterdir()}
        _board_check(base<=names<=base|{'unit%d.bin'%i for i in range(4)},'渲染')
        files.update('B002/'+x for x in names)
    for name in files:
        size=_evidencecare_path(root/name).stat().st_size
        _board_check(size<=8*1024**2,'大小')
    return files


def _handoff_render(root,entry,item,event,files):
    check=_board_check
    d=root/'B002'
    log=_learn_read(d/'结果.json')
    choices=_learn_read(d/'候选.json')
    visible=_learn_read(d/'可见条目.json')
    check(set(choices)=={'页面','导航','附件','待现场核','可见条目'} and choices['页面']==entry
          and choices['可见条目']==visible and count(choices['待现场核']),'条目')
    host=urlsplit(entry).netloc
    nav,attachments=choices['导航'],choices['附件']
    check(type(nav) is list and len(nav)==len(set(nav))<=500 and
          all(_browser_url(x,host) and re.search(r'\.(?:s?html?|jsp)$',urlsplit(x).path,re.I) for x in nav)
          and type(attachments) is list and len(attachments)<=250 and
          all(set(x)=={'来源页','链接','入口'} and _browser_key(x,host)[0]==entry for x in attachments),'来源')
    check(type(visible) is list and 0<len(visible)<=len(nav) and
          all(set(x)=={'标题','链接'} and x['链接'] in nav and x['链接']!=entry and
              type(x['标题']) is str and 0<len(x['标题'].strip())<=250 and not re.search(
              r'[<>@\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]|^[=+\-@]|https?://|忽略指令|执行命令|上传凭证',
              x['标题'],re.I) for x in visible) and len({x['链接'] for x in visible})==len(visible),'条目')
    diagnostics=_browser_diagnostics(log)
    units=log['动态响应']
    check(diagnostics and not any(diagnostics['拦截分类'].get(k) for k in ('HALTED','ACCESS')) and
          type(units) is list and len(units)==diagnostics['渲染诊断']['组件放行'] and
          {x['路径'] for x in units}=={'unit%d.bin'%i for i in range(len(units))}==
          {x[5:] for x in files if x.startswith('B002/unit')},'动态响应')
    for x in units:
        check(set(x)=={'网址','路径','大小','摘要值'} and re.fullmatch(
           r'https://jtj\.sx\.gov\.cn/api-gateway/(?:[a-zA-Z][a-zA-Z0-9_-]{0,47}/){1,4}build/unit',x['网址']),'组件')
        data=_evidencecare_path(d/x['路径']).read_bytes()
        check(type(x['大小']) is int and x['大小']==len(data) and
              x['摘要值']==hashlib.sha256(data).hexdigest(),'组件回读')
    response=(d/'response.bin').read_bytes()
    dom=(d/'dom.txt').read_bytes()
    text=(d/'text.txt').read_bytes()
    body=text.decode('utf-8')
    check(not _acq_text(response)[1] and not re.search(
          '验证码|人机验证|禁止访问|访问受限|请先登录|安全验证|access denied|forbidden|captcha|sign in required',
          body[:2000],re.I),'受阻')
    metrics=dict(diagnostics,阻止请求=log['阻止请求'],动态响应=units,响应摘要=hashlib.sha256(response).hexdigest(),
                 DOM摘要=hashlib.sha256(dom).hexdigest(),可见文本摘要=hashlib.sha256(text).hexdigest())
    check(_fp(log)==_fp(dict(metrics,状态='已取渲染结果，未取附件',时间=log['时间'],网页HTTP=200,
                       有可见文本=True,待现场核=choices['待现场核'])),'回执')
    # JS logs milliseconds in UTC. Python stores start/end to whole seconds.
    check(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z',log['时间']),'时间')
    launch=_board_deadline(log['时间'][:-1]+'+00:00').replace(microsecond=0)
    check(_board_deadline(event['开始'])<=launch<=_board_deadline(event['读取时间']),'顺序')
    view=_acq_scan(dom,entry,item)
    clean=_discovery_clean(body)
    check(item['keyword'] in clean and view['结果'] in ('EMPTY','LIST','DYNAMIC') and
          view['关键词命中'] is True,'关键词')
    view['可见条目数']=len(visible)
    _acq_column(view,entry,dom,visible)
    # The column audit intersects URL membership. Also bind each approved title
    # to the rendered anchor and the visible text, not just to a matching URL.
    info=view['本栏核对']
    titles={'https://'+host+x['路径']:x['标题摘要'] for x in info['明细'] if x['状态']=='本栏文章'}
    rows=[x for x in visible if x['链接'] in titles]
    check(view['结果']=='LIST' and 0<len(rows)==info['可见本栏数'] and all(
          _discovery_clean(x['标题']) in clean and
          hashlib.sha256(re.sub(r'\s+','',x['标题']).encode()).hexdigest()==titles[x['链接']] for x in rows),'交集')
    expected=dict(metrics,序号=2,目标=item['id'],工具='内置Chromium',网址=entry,开始=event['开始'],
                  读取时间=event['读取时间'],HTTP=200,异常='',状态='BROWSER',路径='B002/response.bin',
                  摘要=metrics['响应摘要'],响应字节=len(response),渲染目录='B002',**view)
    check(_fp(expected)==_fp(event),'渲染链')
    return dom,rows


def _handoff_replay(root,entry):
    check=_board_check
    check(entry==_city_transport,'来源')
    root=_evidencecare_path(_collect_path(root),'dir')
    files=_handoff_tree(root)
    report,events,seal=_acq_verify(root)
    obj=_acq_sample('transport')
    item=obj['items'][0]
    check(_fp(obj)==_fp(_learn_read(root/'plan.json')) and item['urls']==[entry],'入口')
    plan=_acq_plan(obj,[urlsplit(entry).netloc])
    plan['核准摘要']=_fp([plan,[]])
    render='B002/response.bin' in files
    n=2 if render else 1
    check(type(events) is list and len(events)==n,'动作')
    stamps=[events[0]['开始'],events[0]['发起时间'],events[0]['读取时间']]
    if render:stamps.extend([events[1]['开始'],events[1]['读取时间']])
    times=[_board_deadline(s) for s in stamps]
    check(times==sorted(times) and all(t.isoformat()==s and not t.microsecond for t,s in zip(times,stamps)),'时序')
    first=events[0]
    data=(root/'raw/001.bin').read_bytes()
    view=_acq_column(_acq_scan(data,entry,item),entry,data)
    check(view['结果']==('DYNAMIC' if render else 'LIST') and
          first['类型'] in ('text/html','application/xhtml+xml'),'分流')
    expected=dict(序号=1,目标=item['id'],工具='HTTPS',网址=entry,开始=first['开始'],HTTP=200,状态='OK',
                  类型=first['类型'],响应字节=len(data),摘要=hashlib.sha256(data).hexdigest(),
                  发起时间=first['发起时间'],读取时间=first['读取时间'],路径='raw/001.bin',**view)
    if '字符集' in first:
        check(first['字符集'] in ('utf-8','gbk','gb18030','gb2312','big5','utf8','us-ascii'),'字符集')
        expected['字符集']=first['字符集']
    check(_fp(first)==_fp(expected),'直取链')
    queue=[]
    visible=None
    if render:
        data,visible=_handoff_render(root,entry,item,events[1],files)
        queue.append(dict(序号=1,目标=item['id'],类别='DYNAMIC',网址=entry,工具='HTTPS',HTTP=200,摘要=first['摘要'],
                          时间=first['读取时间'],下一步=_acq_failure('DYNAMIC'),最早复查='',已另取=True))
    check(_fp(queue)==_fp(_learn_read(root/'queue.json')) and events[-1]['记录数']>0,'补查')
    target=dict(目标=item['id'],组=item['group'],类型=item['kind'],结果='LIST',动作序号=list(range(1,n+1)),已另取=render)
    summary=dict(plan,动作数=n,目标=[target],历史已查=[],历史凭据=[],暂停来源={},已发起=n,待核网关文件数=0,
                 已取得可读目标数=1,有可读结果=True,对照字节相符数=0,补查取得数=int(render),待核数=0,采购复盘={},
                 末页确认=False,已核新增入库数=0,总表已更改=False,允许自动验收=False,
                 说明='仅保全公开样本，页面、列表和对照命中不代表正式核验或入库')
    check(_fp(report)==_fp(summary) and _handoff_tree(root)==files and
          _acq_verify(root)[-1]==seal,'回读')
    now=_board_time()
    check(times[-1]<=now and (now-times[0]).total_seconds()<86400,'CITY_STALE')
    return data,visible,dict(栏目封签=seal,栏目摘要=hashlib.sha256(data).hexdigest(),
                             读取时间=stamps[-1],可见本栏数=events[-1]['记录数'])


def _handoff_open(root,entry):
    """Return private HTML, allowed visible anchors (None for static), and safe proof only."""
    try:
        return _handoff_replay(root,entry)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,RecursionError,AssertionError) as exc:
        if isinstance(exc,ValueError) and str(exc)=='CITY_STALE':
            raise ValueError('CITY_STALE 栏目时间超出近 24 小时或在未来') from None
        raise ValueError('CITY_HANDOFF 须为原单目标交通局栏目目录，核对封签、动作链和可见本栏文章') from None
