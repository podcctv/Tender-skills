# Verified observation replay for collection rounds. No fetching, ledger edits or changes to the catalogue.
@lru_cache(maxsize=1)
def _feedback_scanner():
    from types import SimpleNamespace
    pc_batch=SimpleNamespace(_GUIDE_DOMAIN=_GUIDE_DOMAIN)
    # bundle:feedbackscan:start
    import runpy
    return runpy.run_path(str(Path(__file__).with_name('pagecheck.py')))['pc_scan']
    # bundle:feedbackscan:end


def _feedback_samples(day='2025-01-20'):
    raw=b'<html><body><h1>403 Forbidden</h1></body></html>'
    return [dict(id='R'+str(n),kind='导航',code='999999',group='X2',url=url,final_url=url,
                 time=day+'T00:00:00+08:00',status=403,sha256=hashlib.sha256(raw).hexdigest(),
                 size=len(raw),content=raw)
            for n,url in enumerate(('https://a.example.gov.cn/','https://c.example.gov.cn/'),1)]


def _feedback_observe(entry,area,urls,today,now,simulate,info):
    check=_board_check
    url=entry.get('url')
    check(url in urls and _learn_allowed(url),'未匹配本级已知入口')
    check(entry.get('final_url')==url,'独立核对入口与落地地址')
    check(simulate or not any(entry.get(k) for k in ('虚构示例','演练','simulate','demo')),'演练禁止混入实测')
    check(entry.get('exit',0)==0 and entry.get('network','') in ('','ok','direct'),'传输或网络环境待核')
    stamp=entry.get('time')
    day=_learn_day(stamp,now)
    check(iso(day)<=today,'读取时间超过核查日')
    raw=entry.get('content')
    check(isinstance(raw,bytes) and 0<len(raw)<=8*1024**2 and type(entry.get('size')) is int and
          len(raw)==entry['size'] and hashlib.sha256(raw).hexdigest()==entry.get('sha256'),'原始响应长度或摘要待核')
    head=raw[:4096].lower()
    check(not any(s in head for s in (b'upstream connect error',b'reset reason: remote connection failure',
        b'proxy authentication required',b'proxy error',b'dns resolution failure',b'blocked by proxy',
        b'x-mitmproxy-blocked-reason',b'connection termination')),'代理或链路错误不计源站反馈')
    status=entry.get('status')
    check(type(status) is int and (status in (200,401,403,404,410,429) or 500<=status<600),'状态码待核')
    info.update(入口网址=url,观察日=day,HTTP=status,原响应摘要=entry['sha256'])
    is_html=re.search(br'<(?:!doctype\s+html|html\b|head\b|body\b)',head)
    if status==200 or (status in (401,403) and is_html):
        check(is_html,'未见原始网页')
        page=_feedback_scanner()(raw,url,url)
        check(status==200 or page['类型']=='受阻','失败响应与页面分类不一致')
        info.update(页面类型=page['类型'],识别条数=page['记录数'])
        if simulate:
            check(page['类型']=='受阻','演练仅核对虚构受阻页面')
            signal='受阻';sha=page['摘要值']
        else:
            # A raw scan can supply a signal, never a reviewed multi-page boundary.
            report=dict(虚构示例=False,页面=[page],页面数=1,边界候选='未证明',末页确认=False,允许自动结案=False)
            _,_,signal,sha=_learn_signal(report,day,now)
    else:
        check(not simulate and entry.get('origin_verified') is True,'源站异常未经核实')
        http=dict(入口网址=url,读取时间=stamp,状态码=status)
        _,_,signal,sha=_learn_signal(http,None,now)
    return _learn_row(area,entry['group'],url,day,signal,sha,'演练' if simulate else '实测')


def _feedback_process(observations,history,out,year,day,simulate=False):
    """Merge only known local routes. Never use an off-roster record for cross-site scoring."""
    today=iso(day);now=_board_time()
    _board_check(type(simulate) is bool and today and today<=now.date(),'反馈排序日须为已到公历日')
    if simulate:
        state,area,_=_learn_demo(today)
        areas={'999999':area}
    else:
        state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
        areas={k:v for k,v in _catalog(year)[1].items() if k not in _CAT_OUT}
    terms=_guide_terms()
    codes={v:k for k,v in areas.items()}
    plans={}
    def known(area,group):
        if area not in codes or group not in terms or (simulate and group!='X2'):return set()
        if (area,group) not in plans:
            plan=_guide_plan(state,area,[group])
            urls={a['入口'] for a in plan['路线'][0]['本级入口'] if _learn_allowed(a['入口'])}
            plans[area,group]=plan,urls
        return plans[area,group][1]
    previous=[]
    if history:
        previous,_=_learn_merge(_learn_files(history),today,simulate)
    valid=[r for r in previous if r['入口网址'] in known(r['地区'],r['检索组'])]
    incoming=[];checked=[]
    for no,entry in enumerate(observations,1):
        if entry.get('kind')!='导航':continue
        info=dict(序号=no,纳入学习=False)
        checked.append(info)
        try:
            area=areas.get(entry.get('code'))
            group=entry.get('group')
            urls=known(area,group)
            if not urls:
                info['原因']='区划、检索组或本级入口待核'
                continue
            info.update(地区代码=codes[area],检索组=group)
            row=_feedback_observe(entry,area,urls,today,now,simulate,info)
            incoming.append(row)
            info.update(纳入学习=True,反馈号=row['反馈号'],信号=row['信号'],原因='已核对响应')
        except (ValueError,TypeError,KeyError,IndexError,OverflowError,AttributeError,RecursionError,AssertionError) as e:
            # Do not echo untrusted path, time, query or parser exception text.
            allowed=('未匹配本级已知入口','独立核对入口与落地地址','演练禁止混入实测','传输或网络环境待核',
                     '读取时间超过核查日','原始响应长度或摘要待核','代理或链路错误不计源站反馈','状态码待核',
                     '未见原始网页','失败响应与页面分类不一致','源站异常未经核实','读取时间超前')
            info['原因']=str(e) if str(e) in allowed else '原始网页、响应或读取时间待核'
    clean=[]
    if valid or incoming:clean,_=_learn_merge(itertools.chain(valid,incoming),today,simulate)
    before=_learn_index(valid,today)
    after=_learn_index(clean,today)
    changes=[];routes=[];holds=0
    for area,group in sorted({(z,g) for z,g,u in after}):
        base=plans[area,group][0]
        old=_learn_adjust(base,state,before,today)['路线'][0]
        new=_learn_adjust(base,state,after,today)['路线'][0]
        routes.append(dict(地区=area,地区代码=codes[area],**new))
        holds+=len(new['限流暂缓入口'])
        a={v['入口']:(i,v) for i,v in enumerate(old['本级入口'],1)}
        b={v['入口']:(i,v) for i,v in enumerate(new['本级入口'],1)}
        for url in dict.fromkeys([*b,*a]):
            prev,x=a.get(url,('',{}));rank,y=b.get(url,('',{}))
            changes.append(dict(代码=codes[area],检索组=group,入口=url,原序位=prev,新序位=rank,
                                原分=x.get('排序分',''),新分=y.get('排序分',''),信号=y.get('最近信号',''),
                                探索轮换=y.get('探索位',False),建议=y.get('建议','暂缓')))
    summary=dict(虚构示例=simulate,区划年份=year,排序日期=day,观察记录=len(checked),纳入学习=len(incoming),
                 仅保留线索=len(checked)-len(incoming),历史非本级排除=len(previous)-len(valid),累计反馈=len(clean),
                 新增反馈=len(clean)-len(valid),重复反馈=len(valid)+len(incoming)-len(clean),限流暂缓入口数=holds,
                 在册排序分有变化=sum(m['原分']!=m['新分'] and m['新分']!='' and m['原分']!='' for m in changes),
                 序位有变化=sum(m['原序位']!=m['新序位'] for m in changes),
                 复核建议=dict(Counter(x['建议'] for x in after.values())),
                 最近信号=dict(Counter(x['最近信号'] for x in after.values())),
                 已参考团队总表=False,允许自动维护=False,允许据此结案=False,总表已更改=False)
    out.mkdir(parents=True,exist_ok=False,mode=0o700)
    if clean:
        _catalog_csv(out/'反馈.csv',_learn_fields,(r.values() for r in clean))
        replay,_=_learn_merge(_learn_files([out/'反馈.csv']),today,simulate)
        _board_check(clean==replay,'累计反馈回读不一致')
    _catalog_csv(out/'排序变动.csv','代码 检索组 入口 原序位 新序位 原分 新分 信号 探索轮换 建议'.split(),
                 (m.values() for m in changes))
    _catalog_csv(out/'复查建议.csv',_learn_head,([*key,'未核团队状态',*v.values()] for key,v in after.items()))
    write(out/'下一轮路线.json',dict(**summary,用途='仅供复查，执行前须核对最新团队停用和限流状态',路线=routes))
    write(out/'逐项处理.json',checked)
    write(out/'学习摘要.json',summary)
    return summary


def _feedback_selftest():
    day='2025-01-20'
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        rows=_feedback_samples(day)
        first=_feedback_process(rows,[],root/'a',2026,day,True)
        second=_feedback_process(rows,[root/'a'/'反馈.csv'],root/'b',2026,day,True)
        _board_check(first['新增反馈']==second['累计反馈']==2 and second['新增反馈']==0 and
                     second['最近信号']=={'跨站受阻':2} and second['在册排序分有变化']==0 and
                     (root/'a'/'反馈.csv').read_bytes()==(root/'b'/'反馈.csv').read_bytes(),'反馈演练失败')
        return dict(状态='通过',虚构示例=True,累计反馈=2,重复导入新增=0,允许自动维护=False)
