"""Local immutable snapshots for authorized sales research. No network calls or team state."""
def _pulse_parser(sub):
    p = sub.add_parser('pulse', help='在本地静止副本上核对商机增量、需求及公告待查链接')
    cmd = p.add_subparsers(dest='pulse_cmd', required=True)
    cmd.add_parser('selftest')
    cmd.add_parser('demo').add_argument('--out', type=Path, required=True)
    cmd.add_parser('verify').add_argument('--store', type=Path, required=True)
    r = cmd.add_parser('refresh')
    for key in ('batch', 'root', 'scenes', 'bulletins'):
        r.add_argument('--' + key, action='append', default=[], type=Path)
    r.add_argument('--index', type=Path)
    r.add_argument('--as-of', required=True)
    r.add_argument('--store', required=True, type=Path)


_pulse_schema = 'policy-pulse-1'
_pulse_fields = ('阶段 状态 优先级 评分 预算有据 政策有据 金额性质 金额元 金额待核 截止日 跟进日 '
                 '动作 供应商 项目名称 标包 轮次 实施地区 核验日 领域 拦截原因 证据指纹').split()


def _pulse_path(p):
    _board_check(not str(p).startswith(('//','\\\\')), '不能使用网络共享路径')
    p = Path(p).absolute()
    for q in (p, *p.parents):
        if q.is_symlink() or (q.exists() and getattr(q.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('输入和输出须为独立本地目录，不能经链接或重解析点')
    return p.resolve()


def _pulse_batches(paths, roots):
    targets = set()
    for root in roots:
        root = _pulse_path(root)
        _board_check(root.is_dir(), '请指定专用批次副本根目录')
        found = [p for p in root.iterdir() if (p / 'results.json').is_file()]
        _board_check(found, '指定根目录的直接子目录未发现批次')
        paths = [*paths, *found]
    for path in paths:
        path = _pulse_path(path)
        f = _guard_path(_pulse_path(path / 'results.json' if path.is_dir() else path))
        _board_check(f.name == 'results.json' and f.is_file() and present(read(f).get('范围号')),
                     '持续分析需要带固定范围号的 results.json 静止副本')
        targets.add(f.parent)
    return sorted(targets)


def _pulse_private(data):
    """Stop before rendering obvious contact details, private URL arguments or tokens."""
    from urllib.parse import unquote
    sensitive = re.compile(r'(?i)(?<![a-z0-9])(?:\+?86[- ]?)?1[3-9]\d[- ]?\d{4}[- ]?\d{4}(?![a-z0-9])|'
                           r'(?<!\d)0\d{2,3}[- ]\d{7,8}(?!\d)|[\w.+-]+@[\w.-]+\.\w+|'
                           r'联系人[：:]|联系电话[：:]|(?:token|signature|secret|password|authorization|cookie)\s*[:=]')
    def check(x):
        if isinstance(x,dict):
            for y in x.values():
                check(y)
        elif isinstance(x,(list,tuple)):
            for y in x:
                check(y)
        elif isinstance(x,str):
            if re.fullmatch(r'(?:[A-Za-z]{0,2}[0-9a-f]{20,64})',x):
                return
            import unicodedata
            text = unicodedata.normalize('NFKC',unquote(unquote(x)))
            _board_check(not sensitive.search(text),'存在疑似联系方式或敏感参数，请先在授权副本中脱敏并复核')
    check(data)


def _pulse_day(raw, day):
    _board_check(isinstance(raw, dict) and set(raw) in ({'date','count','archived','urls'},
                  {'date','count','archived','urls','虚构示例'}), '日报仅收日期、归档标志、条数和原文链接')
    d, urls = _trace_date(raw['date']), raw['urls']
    _board_check(d and d <= day and type(raw['archived']) == bool and type(raw.get('虚构示例', False)) == bool
                 and isinstance(urls,list) and count(raw['count']) and raw['count'] == len(urls)
                 and (raw['archived'] or not urls), '日报日期、计数或归档状态不符')
    from urllib.parse import unquote
    links, held = set(), []
    def defer(site, pos):
        _board_check(isinstance(site,str) and len(site)<=253 and
                     re.fullmatch(r'[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',site), '日报待核项只允许公开域名')
        _pulse_private(site)
        held.append(dict(序号=pos,来源站点=site.lower()))
    for pos,s in enumerate(urls,1):
        if isinstance(s,dict):
            _board_check(set(s)=={'site','withheld'} and s['withheld'] is True,'请保留原序号并仅提供公开站点')
            defer(s['site'],pos)
            continue
        _board_check(isinstance(s,str) and len(s)<=2048 and validurl(s) and
                     not re.search(r'[\x00-\x20\\#@]',s), '只收无凭据的公开原文地址')
        u = urlsplit(s)
        _board_check(not re.search(r'[\x00-\x20\\#?@]',unquote(unquote(u.path))), '链接编码后含敏感字符')
        _board_check(re.fullmatch(r'[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',u.netloc), '日报需公开域名')
        _pulse_private(s)
        if '?' in s:
            parts = u.query.split('&')
            keys = {kv.partition('=')[0] for kv in parts}
            public = (u.hostname.endswith('.gov.cn') and 'infoId' in keys and len(keys)==len(parts)
                      and all(re.fullmatch(r'(?:channelCode=[A-Za-z]\d{1,8}|infoId=\d{1,10}|bz=\d)',x)
                              for x in parts))
            if not public:
                defer(u.netloc,pos)
                continue
        links.add(u._replace(netloc=u.netloc.lower()).geturl())
    _board_check(len(links)+len(held)==len(urls), '日报内有重复地址，先核对源端计数')
    return dict(已归档=raw['archived'], 首发链接=sorted(links), 动态待核=held, 源条数=len(urls))


def _pulse_source(a, day, store):
    paths = _pulse_batches(a.batch, a.root)
    _board_check(paths or a.scenes or a.bulletins, '至少指定一份本地来源')
    _board_check(not a.index or paths, '穿透索引需要匹配的原始批次')
    for folder in [*paths, *a.root, *(p.parent.parent for p in a.scenes)]:
        x = _pulse_path(folder)
        _board_check(not (store.is_relative_to(x) or x.is_relative_to(store)), '请将分析库与输入目录分开')
    for f in (*a.scenes, *a.bulletins, *([a.index] if a.index else [])):
        _board_check(not _guard_path(_pulse_path(f)).is_relative_to(store), '请在分析库外准备输入')
    report = idx = None
    modes, days, scenes = set(), {}, {}
    if paths:
        base, ctx = _trace_prepare(paths)
        idx = read(a.index) if a.index else base
        report = _market_scan(base, ctx, idx, day, min(day.year, 2026))
        _market_supplement(paths,report)
        _pulse_private([idx,report['商机'],report['证据索引'],report.get('辅助记录')])
        modes.add(report['虚构示例'])
    for f in a.bulletins:
        raw = read(f)
        rec = _pulse_day(raw,day)
        d = raw['date']
        _board_check(d not in days or days[d]==rec, '同一天的公告清单互相冲突')
        modes.add(raw.get('虚构示例',False))
        days[d] = rec
    for f in a.scenes:
        feed = _scenes_review(f)
        modes.add(feed['虚构示例'])
        code = read(f).get('清单号')
        _board_check(present(code),'持续分析需要稳定场景清单号')
        _board_check(scenes.setdefault(_fp(code),feed)==feed,'同一场景来源含多个版本')
    _board_check(len(modes)==1, '禁止混合演练和实际来源')
    return dict(基准日=day.isoformat(), 虚构示例=modes.pop(), 公告=days, 场景=scenes, 全景=report, 索引=idx,
                使用复核索引=bool(a.index))


def _pulse_leads(src):
    rows = {}
    for r in (src['全景'] or {}).get('商机',[]):
        k = r['线索号']
        _board_check(k not in rows, '商机编号重复')
        rows[k] = {f:r.get(f,'') for f in [*_pulse_fields, '线索号','项目键','下一步','采购人','区划代码','业务编号']}
        rows[k].update(类别='全景', 证据指纹=_fp([r['证据'],r['来源节点'],r['并列待查节点']]))
    mapped = {}
    for key, feed in sorted(src['场景'].items()):
        for r in feed['需求']:
            if max(r['日期'],r['核验日']) > src['基准日']:
                continue
            k = r['线索号']
            loc = (r['原件摘要'], r['定位'])
            _board_check(mapped.setdefault(loc,k)==k,'同一原件位置指向多个场景，请核条目编号')
            _board_check(k not in rows or rows[k]['证据指纹']==r['核验指纹'], '同一场景有多个版本，请明确本期采用的证据')
            rows[k] = dict(线索号=k, 类别='需求', 项目名称=r['标题'], 实施地区=r['实施地区'], 区划代码=r['行政代码'],
                领域=' / '.join(r['方向']), 阶段='场景需求', 状态='采购待核', 优先级='观察', 评分=0,
                核验日=r['核验日'], 证据指纹=r['核验指纹'], 定位=r['定位'], 原件摘要=r['原件摘要'],
                下一步='核需求单位、预算与采购意向。仅凭场景清单不判断采购成立')
    return rows


def _pulse_diff(now, prev, day):
    old = prev.get('当前', {})
    lost = dict(prev.get('未见', {}))
    changes, due = [], []
    for k in sorted(set(old) | set(now)):
        a, b = old.get(k), now.get(k)
        if b is None:
            lost[k] = dict(上次可见=prev['基准日'], 末次记录=a)
            label = '本期未见'
        elif k in lost:
            a = lost.pop(k)['末次记录']
            label = '再次出现'
        elif a is None:
            label = '新增' if prev else '基线'
        else:
            label = ''
        fields = [f for f in _pulse_fields if a and b and a.get(f)!=b.get(f)]
        if fields==['跟进日']:
            fields = []
        if not label and fields:
            label = next((v for keys,v in [
                (['阶段','状态','动作'],'阶段或状态变化'), (['截止日'],'窗口变化'),
                (['金额性质','金额元','金额待核'],'金额变化'), (['优先级','评分'],'评级变化'),
                (['证据指纹','政策有据','预算有据'],'证据变化'), (['跟进日'],'跟进日更新')
            ] if any(x in fields for x in keys)), '信息更新')
        if label:
            changes.append(dict(线索号=k,变化=label,变化字段=fields,此前=a,本期=b))
        if b and b['类别']=='全景' and b['优先级'] in ('P0','P1','P2'):
            end = _trace_date(b['截止日'])
            follow = _trace_date(b['跟进日'])
            days = (end-day).days if end else None
            if days is not None and 0<=days<=7 or follow and follow<=day:
                due.append(dict(线索号=k, 距截止天数=days, 七天内截止=days is not None and 0<=days<=7,
                                跟进到期=bool(follow and follow<=day)))
    due.sort(key=lambda x:(now[x['线索号']]['优先级'],x['距截止天数'] if x['距截止天数'] is not None else 99999,
                           -now[x['线索号']]['评分'], x['线索号']))
    return changes,lost,due


def _pulse_daily(src,prev):
    # The daily file is a delta. No implied success or deletion on missing dates.
    days = dict(prev.get('日报',{}))
    known = {u for r in days.values() for u in r['首发链接']}
    for d,r in src['公告'].items():
        if d in days and days[d]['已归档']:
            _board_check(r['已归档'] and set(days[d]['首发链接']) <= set(r['首发链接'])
                         and days[d]['源条数']<=r['源条数'],
                         '已归档日报退回或链接减少，保留上期，先核来源')
        days[d] = r
    links = {}
    for d in sorted(days):
        for url in days[d]['首发链接']:
            links.setdefault(url,d)
    evidence = {}
    for r in (src['全景'] or {}).get('证据索引',[]):
        if r['链接']:
            evidence.setdefault(r['链接'],set()).add(r['节点号'])
    candidates = [dict(首见日期=d,链接=u,新增=bool(prev) and u not in known,
                       对应节点=sorted(evidence.get(u,[])),
                       处置='同址待比对' if u in evidence else '待取原件')
                  for u,d in sorted(links.items(),key=lambda item:(item[1],item[0]))]
    return dict(sorted(days.items())), candidates


def _pulse_analyze(src, prev, day):
    leads = _pulse_leads(src)
    changes,lost,due = _pulse_diff(leads,prev,day)
    days,queue = _pulse_daily(src,prev)
    feeds = list(src['场景'].values())
    report = src['全景'] or {}
    stats = dict(全景线索=report.get('汇总',{}).get('线索数',0), 优先级分布=report.get('汇总',{}).get('优先级分布',{}),
        场景需求=len(leads)-len(report.get('商机',[])), 能力行数=sum(max(v['日期'],v['核验日'])<=src['基准日'] for r in feeds for v in r['能力']),
        场景待核行数=sum(len(r['待核']) for r in feeds),
        场景时间排除=sum(max(v['日期'],v['核验日'])>src['基准日'] for r in feeds for v in r['需求']),
        本期变动=len(changes) if prev else 0, 变化分类=dict(Counter(v['变化'] for v in changes)),
        本期未见累计=len(lost), 跟进提醒=len(due), 七天内截止=sum(int(v['七天内截止']) for v in due),
        日报源条数=sum(x['源条数'] for x in days.values()), 动态待核数=sum(len(x['动态待核']) for x in days.values()),
        日报地址=len(queue), 新增地址=sum(v['新增'] for v in queue),
        日报未归档=[k for k,v in days.items() if not v['已归档']],
        已归档零条=[k for k,v in days.items() if v['已归档'] and not v['源条数']])
    return dict(格式=_pulse_schema, 虚构示例=src['虚构示例'], 基准日=src['基准日'], 上期日期=prev.get('基准日',''),
                批次=report.get('源快照',{}), 使用复核索引=src['使用复核索引'], 变动=changes, 当前=leads, 未见=lost, 提醒=due,
                日报=days, 公告队列=queue, 汇总=stats, 有全景=bool(report), 场景来源=sorted(src['场景']))


def _pulse_output(out, data):
    write(out/'增量.json', data)
    fields = '线索号 类别 项目名称 实施地区 标包 轮次 阶段 状态 优先级 评分 截止日 跟进日 金额性质 金额元 领域 下一步 证据指纹'.split()
    def table(name, headers, rows):
        _catalog_csv(out/(name+'.csv'),['虚构示例','基准日',*headers],
                     (['是' if data['虚构示例'] else '否',data['基准日'],*row] for row in rows))
    table('跨期变化',['变化','变化字段',*fields,*['此前'+f for f in fields]],
          ([x['变化'],' / '.join(x['变化字段']),*[(r or {}).get(k,'') for r in (x['本期'],x['此前']) for k in fields]]
           for x in data['变动']))
    table('近期跟进',['距截止天数','七天内截止','跟进到期',*fields],
          ([x['距截止天数'],x['七天内截止'],x['跟进到期'],*[data['当前'][x['线索号']].get(k,'') for k in fields]]
           for x in data['提醒']))
    table('未见复核',['上次可见',*fields],([x['上次可见'],*[x['末次记录'].get(k,'') for k in fields]]
                                      for x in data['未见'].values()))
    table('场景需求',fields+['定位','原件摘要'],([r.get(k,'') for k in fields+['定位','原件摘要']]
                                                 for r in data['当前'].values() if r['类别']=='需求'))
    table('日报待查',['首见日期','链接','新增','同址节点','处置'],
          ([x['首见日期'],x['链接'],x['新增'],' '.join(x['对应节点']),x['处置']] for x in data['公告队列']))
    table('动态待核',['日期','日报原序号','来源站点','处置'],
          ([d,t['序号'],t['来源站点'],'回原日报核对，勿传播校验参数'] for d,x in data['日报'].items() for t in x['动态待核']))
    table('日报覆盖',['日期','状态','源条数','保留链接','动态待核'],([d,'已归档' if x['已归档'] else '未归档，待复查',
                                          x['源条数'] if x['已归档'] else '',len(x['首发链接']),len(x['动态待核'])] for d,x in data['日报'].items()))
    with (out/'商机增量工作台.html').open('x',encoding='utf-8', newline='\n') as f:
        f.write(_pulse_html(data))


def _pulse_manifest(folder):
    result = {}
    for f in sorted(folder.iterdir()):
        if f.name != 'manifest.json':
            result[f.name] = hashlib.sha256(_guard_path(f).read_bytes()).hexdigest()
    return result


def _pulse_load(store, head, deep=True):
    data = None
    seen = set()
    while head:
        _board_check(isinstance(head,str) and re.fullmatch('[0-9a-f]{64}',head) and head not in seen,
                     '快照引用无效或重复')
        seen.add(head)
        folder = _pulse_path(store/'快照'/head)
        meta = read(_guard_path(folder/'manifest.json'))
        _board_check(_fp(meta)==head and meta['格式']==_pulse_schema
                     and meta['文件']==_pulse_manifest(folder), '历史文件已变，请从可信副本核实后再续算')
        if data is None:
            data = read(folder/'增量.json')
            _board_check(data['格式']==_pulse_schema and data['基准日']==meta['日期'],'快照信息不一致')
        head = meta['上期']
        if not deep:
            break
    return data, len(seen)


def _pulse_head(store):
    f = _guard_path(store/'latest.json')
    if not f.exists():
        return ''
    rec = read(f)
    _board_check(set(rec)=={'快照'} and rec['快照'],'快照入口损坏')
    return rec['快照']


def _pulse_lock(folder):
    # One writer per local store. The OS releases the byte lock after a crash.
    handle = _guard_path(folder/'.pulse.lock').open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            if handle.tell()==0:
                handle.write(b'0')
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise ValueError('增量库被占用或无法加锁，保留上一版') from None
    return handle


def _pulse_refresh(a):
    day = _trace_date(a.as_of)
    _board_check(day and day.year>=2023,'请指定有效基准日')
    store = _pulse_path(a.store)
    _board_check(not store.exists() or store.is_dir(),'请指定专用增量目录')
    src = _pulse_source(a,day,store)
    store.mkdir(mode=0o700,parents=True,exist_ok=True)
    _board_check(all(p.name in {'.pulse.lock','快照','latest.json'} or
                     p.name.startswith('.pulse-tmp-') for p in store.iterdir()), '请另指定专用分析库')
    with _pulse_lock(store):
        shelf = _pulse_path(store/'快照')
        shelf.mkdir(mode=0o700,exist_ok=True)
        old = _pulse_head(store)
        if old:
            prev,_ = _pulse_load(store,old)
            _board_check(src['基准日']>=prev['基准日'],'日期早于上期，回放请用另一个库')
            _board_check(src['虚构示例']==prev['虚构示例'],'演练与实际来源请分库')
            _board_check(not prev['使用复核索引'] or a.index,'上期带有复核索引，请先重新生成并核实本期索引')
            _board_check(set(prev['批次'])<=set((src['全景'] or {}).get('源快照',{})),
                         '缺上期范围，请补回静止批次。本期不替换基线')
            _board_check(set(prev['场景来源']) <= set(src['场景']),'缺上期场景来源，暂停更新')
        else:
            prev = {}

        data = _pulse_analyze(src,prev,day)
        # A daily list can be supplied incrementally. Hash the merged history, not just this invocation.
        key = _fp({**src, '公告':data['日报']})
        dest = shelf/old
        if not old and any(shelf.iterdir()):
            extras = list(shelf.iterdir())
            _board_check(len(extras)==1,'快照入口已丢失，请先核对历史')
            candidate = extras[0].name
            incomplete,depth = _pulse_load(store,candidate)
            _board_check(depth==1 and incomplete==data and read(extras[0]/'manifest.json')['来源']==key,
                         '首次快照中断，请使用初次输入重试')
        if old and key==read(dest/'manifest.json')['来源']:
            _board_check(src==_pulse_source(a,day,store) and _pulse_head(store)==old,'核对期间输入已变')
            return dict(状态='复用',本次变动=0,本次新增地址=0,快照=old,目录=str(dest),虚构示例=prev['虚构示例'],汇总=prev['汇总'])
        with tempfile.TemporaryDirectory(prefix='.pulse-tmp-',dir=store) as tmp:
            new = Path(tmp)/'snapshot'
            new.mkdir(mode=0o700)
            if src['全景']:
                _market_save(new,src['全景'],src['索引'])
            _pulse_output(new,data)
            meta = dict(格式=_pulse_schema, 日期=src['基准日'], 上期=old, 来源=key, 文件=_pulse_manifest(new))
            head = _fp(meta)
            write(new/'manifest.json',meta)
            temp = Path(tmp)/'latest.json'
            write(temp,dict(快照=head))
            _board_check(src==_pulse_source(a,day,store) and _pulse_head(store)==old,'来源或上期入口变化，停止发布')
            if old:
                _pulse_load(store,old,False)
            dest = _pulse_path(shelf/head)
            if not dest.exists():
                new.rename(dest)
            _pulse_load(store,head,False)
            os.replace(temp,store/'latest.json')
        return dict(状态='新增快照' if old else '初始基线',快照=head,目录=str(dest),
                    虚构示例=data['虚构示例'],汇总=data['汇总'],本次变动=data['汇总']['本期变动'],
                    本次新增地址=data['汇总']['新增地址'])


def _pulse_demo(root):
    _board_check(not root.exists() and not root.is_symlink(),'请指定新的演练目录')
    batches = root/'演练批次'
    _,_,idx = _market_demo(batches)
    scene = _scenes_demo(root/'场景来源')
    a = argparse.Namespace(batch=[],root=[batches],index=root/'首次索引.json',scenes=[scene],
                           bulletins=[],as_of='2026-12-28',store=root/'增量库')
    write(a.index,idx)
    first = _pulse_refresh(a)
    # Deliberately withdraw one budget-chain confirmation in a separate reviewed snapshot.
    record = next(n for n in idx['节点'] if n['项目号']=='SIM-1' and n['类型']=='意向')
    edge = next(e for e in idx['关联'] if record['节点号'] in e.values() and '采购意向' in e.values())
    edge['关联已核'] = False
    a.index = root/'本期索引.json'
    write(a.index,idx)
    a.as_of = '2026-12-31'
    a.bulletins = [root/'演练日报.json']
    write(a.bulletins[0],dict(date=a.as_of,archived=True,count=1,urls=['https://sample.invalid/notice/01'],虚构示例=True))
    second = _pulse_refresh(a)
    third = _pulse_refresh(a)
    _board_check(third['状态']=='复用' and third['快照']==second['快照'] and second['汇总']['场景需求']==1
                 and second['汇总']['本期变动'] and second['汇总']['新增地址']==1, '演练去重或增量异常')
    return dict(演练=True,实证核验=False,首次快照=first['快照'],重复运行=third['状态'],**second)


def _pulse_run(a):
    if a.pulse_cmd=='selftest':
        with tempfile.TemporaryDirectory() as tmp:
            x = _pulse_demo(Path(tmp)/'test')
            return dict(增量自检='通过',实证核验=False,虚构示例=True,汇总=x['汇总'])
    if a.pulse_cmd=='demo':
        return _pulse_demo(a.out)
    if a.pulse_cmd=='verify':
        store = _pulse_path(a.store)
        head = _pulse_head(store)
        _board_check(head,'尚无已提交快照')
        data,total = _pulse_load(store,head)
        _board_check(head==_pulse_head(store),'检查期间有更新，请重试')
        return dict(状态='已核对快照链及文件摘要',快照=head,快照数=total,虚构示例=data['虚构示例'],
                    基准日=data['基准日'],目录=str(store/'快照'/head),汇总=data['汇总'])
    return _pulse_refresh(a)


def _pulse_html(data):
    raw = json.dumps(data, ensure_ascii=False, separators=(',',':'),allow_nan=False)
    return r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>低空经济 · 商机增量工作台</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f7;color:#142e39;font:14px/1.6 system-ui,"Microsoft Yahei",sans-serif}header{background:#102f3b;color:white;border-top:4px solid #20bdad}
main,.bar{max-width:1430px;margin:auto;padding:22px 3%}.bar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1{font-size:25px;margin:0;letter-spacing:1px}.tag{font-size:12px;background:#274957;padding:4px 10px;border-radius:4px;color:#d6f7f4}small{display:block;color:#637981;font-size:12px}header small{color:#b9d7dd;margin-top:5px}
a{color:#126757;overflow-wrap:anywhere}header a{color:#e6fffa;text-decoration:none}header a[hidden]{display:none}button,input,select{font:inherit;color:inherit;background:white;border:1px solid #dbe4e6;border-radius:7px;padding:8px 12px}button{cursor:pointer;text-align:left}button:hover,input:focus,select:focus,button:focus-visible{border-color:#008980}button[aria-pressed=true]{background:#e0f4ee;border-color:#148776;color:#035849}strong,b{font-weight:640}
#tiles{display:grid;gap:10px;grid-template-columns:repeat(5,1fr)}#tiles button{padding:13px 17px}#tiles b{display:block;font-size:29px;font-variant-numeric:tabular-nums;line-height:1.35}
#alert{padding:13px 0;font-size:13px;color:#495f68}.tools{display:flex;gap:9px;flex-wrap:wrap;align-items:center}.tools input{flex:1;min-width:170px}
#count{color:#455f67;margin-left:auto}section{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(310px,1fr);gap:15px;margin-top:13px;align-items:start}article,aside{background:white;border-radius:10px;border:1px solid #dbe4e6;overflow:hidden}
#list{max-height:63vh;overflow:auto}#list button,.cols{display:grid;width:100%;grid-template-columns:100px minmax(0,1fr) 115px;align-items:center;gap:10px;border:0;border-radius:0;border-bottom:1px solid #edf1f2;padding:14px;overflow-wrap:anywhere}
#list button[aria-pressed=true]{box-shadow:inset 3px 0 #128577}.cols{font-size:12px;background:#f9fafb;color:#546972;padding:9px 14px}
i{font-style:normal;font-weight:650;font-size:12px;color:#196450;background:#e8f4ef;padding:4px 7px;border-radius:4px;justify-self:start}
i.warn{background:#fff0df;color:#954914}aside{padding:20px;overflow-wrap:anywhere}h2{font-size:18px;margin:8px 0}h3{font-size:13px;margin:16px 0 8px;color:#425b65}p{margin:6px 0}#diff{border-top:1px solid #e6edef}
.line{padding:7px 0;border-bottom:1px solid #e6edef;display:grid;grid-template-columns:76px 1fr;gap:8px}.next{background:#f1f8f6;padding:12px;border-left:3px solid #20a88c;margin-top:10px}footer{margin-top:14px;color:#566b74;font-size:12px}
@media(max-width:920px){section{grid-template-columns:1fr}#tiles{grid-template-columns:repeat(3,1fr)}#list{max-height:40vh}}
@media(max-width:590px){main,.bar{padding:14px}h1{font-size:21px}#tiles{grid-template-columns:repeat(2,1fr);gap:6px}#tiles button{padding:9px}#tiles b{font-size:22px}#list button,.cols{grid-template-columns:70px minmax(0,1fr) 75px;padding:10px;gap:6px;font-size:12px}i{padding:3px;font-size:11px}#count{margin:0}#q{width:100%;flex-basis:100%}}
</style><header><div class="bar"><div><h1>低空经济 · 商机增量工作台</h1><small id="stamp"></small></div><span class="tag" id="mode"></span><a id="full" hidden href="全国商机全景工作台.html">全国全景与证据链 ↗</a></div></header>
<main><nav id="tiles" aria-label="视图"></nav><div id="alert"></div><div class="tools">
<input type="search" id="q" placeholder="搜索地区、项目、标包、编号或来源" aria-label="搜索"><select id="type" aria-label="分类"></select><select id="priority" aria-label="优先级"></select><button id="reset">清除筛选</button><span id="count" aria-live="polite"></span></div>
<section><article><div class="cols"><span>分类</span><span>线索与地区</span><span>进度</span></div><div id="list"></div></article>
<aside id="detail" aria-live="polite"></aside></section>
<footer>仅覆盖本次授权输入。场景需求和日报链接单列，金额按阶段分别核对。来源未见需复核，不推断项目关闭。优先级用于安排跟进，参加采购前须另核公告原件与资格。</footer></main>
<script type="application/json" id="payload">DATA_HERE</script>
<script>
'use strict';
const $=id=>document.getElementById(id),data=JSON.parse($('payload').textContent),s=data.汇总;
function add(parent,tag,text,cls){let node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;parent.append(node);return node}
const val=x=>x===true?'是':x===false?'否':Array.isArray(x)?x.join(' · ')||'—':x==null||x===''?'—':String(x);
const changes=new Map(data.变动.map(v=>[v.线索号,v]));
const rank=r=>['P0','P1','P2','待核','观察','存量','关闭'].indexOf(r.优先级);
function info(r,t){return {r,t,d:changes.get(r.线索号)}}
const tabs=[
[data.上期日期?'本期变化':'初始基线',data.变动.map(x=>info(x.本期||x.此前,x.变化)).sort((a,b)=>rank(a.r)-rank(b.r)),'按标包和证据对照'],
['近期跟进',data.提醒.map(x=>info(data.当前[x.线索号],x.七天内截止?'七天内截止':'跟进到期')),s.七天内截止+' 项七天内截止'],
['本期线索',Object.values(data.当前).map(r=>info(r,r.阶段)),s.全景线索+' 全景 · '+s.场景需求+' 场景需求'],
['未见待核',Object.values(data.未见).map(x=>info(x.末次记录,'本期未见')),'保留末次记录'],
['公告入口',data.公告队列.map(x=>({r:{项目名称:x.链接,实施地区:x.首见日期,阶段:x.新增?'本期新增':'已列入',状态:x.处置,下一步:'回到官方来源核实原文、公告阶段、项目号与标包。'},t:x.处置,link:x})),s.新增地址+' 新增 · '+s.动态待核数+' 动态待核']];
$('stamp').textContent=(data.上期日期?data.上期日期+' → ':'基准日 ')+data.基准日+'　·　仅供内部核对';
$('mode').textContent=data.虚构示例?'虚构演练 · 无实际商机结论':'本地资料 · 未核条目仅作线索';
$('full').hidden=!data.有全景;
$('alert').textContent=(s.动态待核数?'含参数的入口单列 '+s.动态待核数+' 条，见「动态待核.csv」。 ':'')+'场景清单另列 '+s.能力行数+' 条供给、'+s.场景待核行数+' 条待核。'+(s.日报未归档.length?' 日报尚未归档 '+s.日报未归档.join('、')+'。':'')+(s.已归档零条.length?' 已归档零条 '+s.已归档零条.join('、')+'。':'')+' 日常跟进日单独顺延不计变化。';
let idx=0;
function detail(item){
 const pane=$('detail');pane.replaceChildren();if(!item){add(pane,'p','本页没有匹配的记录。');return}
 const {r,t,d,link}=item;
 add(pane,'i',t);add(pane,'h2',r.项目名称);add(pane,'small',[r.实施地区,r.采购人,r.标包,r.轮次,r.业务编号].filter(Boolean).join(' · '));
 if(t==='本期未见')add(pane,'p','末次可见于 '+data.未见[r.线索号].上次可见+'，本期状态待复核。');
 let diff=add(pane,'div');diff.id='diff';
 function row(k,v){let line=add(diff,'div',null,'line');add(line,'small',k);add(line,'span',v)}
 if(link){row('同址节点',val(link.对应节点));row('首见',link.首见日期)}
 else{
 if(d&&d.变化字段.length){add(diff,'h3','上次记录 → 本期');for(let k of d.变化字段){let v=x=>k==='证据指纹'?val(x).slice(0,12):val(x);row(k,v(d.此前[k])+' → '+v(d.本期[k]))}}
 add(diff,'h3',t==='本期未见'?'上次快照':'线索摘要');
 for(let k of ['阶段','状态','优先级','评分','截止日','跟进日','金额性质','金额元','预算有据','领域','核验日','定位','线索号'])if(val(r[k])!=='—')row(k,val(r[k]));
 }
 add(pane,'p',t==='本期未见'?'检查批次覆盖、项目编号、合并与标包变化，保留原记录。':val(r.下一步),'next')
}
function draw(){
 const term=$('q').value.trim().toLowerCase(),tag=$('type').value,p=$('priority').value;
 const items=tabs[idx][1].filter(({r,t})=>(!tag||tag===t)&&(!p||r.优先级===p)&&[r.项目名称,r.标包,r.采购人,r.业务编号,r.实施地区,r.区划代码,r.线索号,r.领域,t].join(' ').toLowerCase().includes(term));
 const list=$('list');list.replaceChildren();list.scrollTop=0;$('count').textContent=items.length+' / '+tabs[idx][1].length+' 条';
 let last=null,shown=0;
 function more(){
 for(const x of items.slice(shown,shown+100)){
 const {r,t}=x,btn=add(list,'button');btn.setAttribute('aria-pressed',last?'false':'true');if(!last)last=btn;
 add(btn,'i',t,r.优先级==='待核'||t==='本期未见'?'warn':'');let body=add(btn,'span');add(body,'strong',r.项目名称);add(body,'small',[r.实施地区,r.标包,r.轮次].filter(Boolean).join(' · '));
 const state=add(btn,'span');add(state,'b',r.优先级||r.阶段);add(state,'small',x.link?'待核原文':r.截止日||r.阶段);
 btn.onclick=()=>{last.setAttribute('aria-pressed','false');btn.setAttribute('aria-pressed','true');last=btn;detail(x)}
 }
 shown+=100;if(shown<items.length){let m=add(list,'button','再看 100 条');m.onclick=()=>{m.remove();more()}}
 }
 more();detail(items[0]);if(!items.length)add(list,'p','　暂无记录')
}
function show(i){
 idx=i;[...$('tiles').children].forEach((b,n)=>b.setAttribute('aria-pressed',String(n===i)));
 for(let [k,name,map] of [['type','全部分类',x=>x.t],['priority','全部优先级',x=>x.r.优先级]]){
 let sel=$(k);sel.replaceChildren(new Option(name,''));for(let v of new Set(tabs[i][1].map(map)))if(v)sel.add(new Option(v,v));sel.hidden=sel.length===1
 }
 $('q').value='';draw()
}
tabs.forEach(([title,items,cap],i)=>{let b=add($('tiles'),'button',title);add(b,'b',items.length);add(b,'small',cap);b.onclick=()=>show(i)});
$('q').oninput=draw;$('type').onchange=draw;$('priority').onchange=draw;$('reset').onclick=()=>show(idx);
show(tabs.findIndex(t=>t[1].length)<0?0:tabs.findIndex(t=>t[1].length));
</script></html>""".replace('DATA_HERE',raw.replace('<',r'\u003c'))
