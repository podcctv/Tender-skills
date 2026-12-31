# Included in batch.py. Learning is local, reproducible and advisory, never a ledger edit.
_learn_fields = '反馈号 地区 检索组 入口网址 观察日 信号 证据摘要 样本'.split()
_learn_weight = {'边界候选':.85,'列表可读':.5,'单篇':0,'待核':0,'动态壳':0,
                 '跳转':0,'受阻':-.15,'暂缓':0,'服务异常':-.2,'失链':-1}
_learn_head = '地区 检索组 入口网址 状态 近90天观测日 计分日 有效日 失链日 最近观察 最近信号 导航质量 最早复查日 建议'.split()


def _learn_parser(sub):
    actions=sub.add_parser('learn',help='导航反馈、去重和路线排序').add_subparsers(dest='action',required=True)
    for name in ('observe','merge','rank','demo'):
        p=actions.add_parser(name)
        p.add_argument('--out',type=Path,required=True)
        if name in ('rank','observe'):
            p.add_argument('--code',required=True)
            p.add_argument('--year',type=int,choices=range(2023,2027),default=2026)
            if name=='rank':p.add_argument('--group',action='append',required=True)
            else:p.add_argument('--group',required=True)
        if name=='rank':
            p.add_argument('--sheet',type=Path)
            p.add_argument('--table-id')
        if name=='observe':
            p.add_argument('--report',type=Path,action='append',default=[])
            p.add_argument('--http',type=Path,action='append',default=[])
            p.add_argument('--day',help='仅无时间的 scan 报告需补实际读取日')
        if name in ('rank','merge'):
            p.add_argument('--feedback',action='append',type=Path,required=True)


def _learn_allowed(url):
    return bool(url and url==_guide_url(url) and not re.search(
        r'(?i)auth|signature|ticket|access[_-]?key|secret|token|password|bearer|cookie|session|credential|passwd|密钥|令牌|密码|(?<!\d)1[3-9]\d{9}(?!\d)|[a-f0-9]{32}',url))


def _learn_day(stamp,now):
    from datetime import timedelta
    when=_board_deadline(stamp.replace('Z','+00:00'))
    _board_check(when<=now.replace(microsecond=999999),'读取时间超前')
    return when.astimezone(timezone(timedelta(hours=8))).date().isoformat()


def _learn_read(path):
    try:
        f=_guard_path(path)
        _board_check(f.is_file() and 0<f.stat().st_size<=16*1024**2,'核查文件缺失或超限')
        return read(f)
    except (OSError,ValueError,RecursionError):
        raise ValueError('无法读取核查文件。请检查路径、编码、重复键及 16 MiB 单件限制') from None


def _learn_signal(obj,day,now):
    """Import exactly one observation for a column, never one vote per row or page."""
    check=_board_check
    check(isinstance(obj,dict),'需要页面核查结果或 HTTP 记录')
    if set(obj)=={'入口网址','读取时间','状态码'}:
        code=obj['状态码']
        check(type(code) is int and (code in (401,403,404,410,429) or 500<=code<=599),
              '只接受 401、403、404、410、429 或 5xx 的真实 HTTP 异常')
        kind=('失链' if code in (404,410) else '受阻' if code in (401,403) else
              '暂缓' if code==429 else '服务异常')
        return obj['入口网址'],_learn_day(obj['读取时间'],now),kind,_fp(obj)
    pages=obj.get('页面')
    check(obj.get('虚构示例') is False and obj.get('允许自动结案') is False and
          obj.get('末页确认') is False and isinstance(pages,list) and
          0<len(pages)<=300 and len(pages)==obj['页面数'],'须使用非演练的页面核查报告')
    first=pages[0]
    url=first['入口']
    review='栏目' in obj
    check((review and obj['栏目']==url) or (not review and len(pages)==1),'核查栏目不一致')
    stamps=[];signals=[];sha=[]
    for page in pages:
        check(page['入口']==url and re.fullmatch('[a-f0-9]{64}',page['摘要值']) and
              type(page['记录数']) is int and page['记录数']==len(page['记录']),'页面条目不一致')
        sha.append(page['摘要值'])
        if review:stamps.append(_learn_day(page['读取时间'],now))
        if page['类型']=='受阻':kind='受阻'
        elif page['跳转线索'] or (page is first and (page['已换落地页'] or page['网址']!=url)):
            kind='跳转'
        elif page['存在基址标签'] or page['正文初始隐藏'] or page['需现场核记录']:kind='待核'
        elif page['类型']=='列表' and page['记录数']>0:kind='列表可读'
        elif page['类型'] in ('单篇','动态壳'):kind=page['类型']
        else:kind='待核'
        signals.append(kind)
    if review:
        check(not day or day==stamps[0],'实测日与核查记录不一致')
        day=stamps[0]
    else:check(day,'scan 未含读取时间，须提供实际读取日 --day')
    edge=obj['边界候选']
    check(edge in ('页数边界','时间边界','未证明'),'边界类型不符')
    if len(set(signals))>1 or len(set(sha))!=len(sha):kind='待核'
    elif kind=='列表可读' and review:
        notes=[n['下一步'] for n in obj['补查队列'] if n['类别']=='分页']
        if any(re.search('摘要|重复|时区|时间|倒序|不同栏目|页序不连续|后页不一致',s) for s in notes):
            kind='待核'
        elif not notes and edge!='未证明':kind='边界候选'
    return url,day,kind,sha[0]


def _learn_row(zone,group,url,day,kind,sha,sample='实测'):
    values=[zone,group,url,day,kind,sha,sample]
    return dict(zip(_learn_fields,['F'+_fp(values)[:32],*values]))


def _learn_merge(rows,today,demo=False):
    terms=_guide_terms()
    areas={path for year in range(2023,2027) for code,path in _catalog(year)[1].items() if code not in _CAT_OUT}
    data={};total=0
    for row in rows:
        total+=1
        _board_check(total<=200000 and list(row)==_learn_fields and
            all(isinstance(v,str) for v in row.values()),'反馈列数错误或超过二十万行')
        key,zone,group,url,day,kind,sha,sample=row.values()
        _board_check((zone in areas if not demo else zone=='示例省/演示市') and group in terms and
            _learn_allowed(url) and iso(day) and iso(day)<=today and kind in _learn_weight and
            re.fullmatch('[a-f0-9]{64}',sha) and sample==('演练' if demo else '实测') and
            row==_learn_row(zone,group,url,day,kind,sha,sample),
            '反馈地区、组、入口、日期、来源或摘要不合规，演练禁止混入正式反馈')
        _board_check(key not in data or data[key]==row,'反馈号冲突')
        data[key]=row
    _board_check(total>0,'请至少导入一条导航反馈')
    clean=sorted(data.values(),key=lambda v:tuple(v[k] for k in _learn_fields[1:]))
    return clean,dict(输入反馈=total,去重后=len(clean),重复反馈=total-len(clean))


def _learn_files(paths):
    try:
        _board_check(0<len(paths)<=1000,'一次最多一千个反馈文件')
        size=0
        for p in paths:
            fp=_guard_path(p)
            size+=fp.stat().st_size
            _board_check(fp.is_file() and size<=128*1024**2,'反馈文件累计超过 128 MiB 或不是普通文件')
            with fp.open(encoding='utf-8-sig',newline='') as f:
                reader=csv.DictReader(f,strict=True)
                _board_check(reader.fieldnames==_learn_fields,'仅支持八列反馈 CSV，不能导入总表或导航维护表')
                yield from reader
    except (OSError,UnicodeError,csv.Error):
        raise ValueError('无法读取反馈文件，请检查位置和编码') from None


def _learn_index(rows,today):
    # Do not penalise multiple authorities for one proxy/network denial.
    by_key={};blocks={}
    for r in rows:
        url=r['入口网址'];day=r['观察日']
        key=(r['地区'],r['检索组'],url)
        by_key.setdefault(key,{}).setdefault(day,[]).append(r)
        if r['信号']=='受阻':
            blocks.setdefault((day,r['证据摘要']),set()).add(_guide_host(url))
    return {k:_learn_score(days,blocks,today) for k,days in by_key.items()}


def _learn_score(days,blocks,today):
    from datetime import timedelta
    weighted=volume=0.
    retry=''
    good=lost=used=observed=0
    seen=set();recent=''
    for day in sorted(days,reverse=True):
        rows=days[day]
        age=(today-iso(day)).days
        kinds={v['信号'] for v in rows}
        if age==0 and '暂缓' in kinds:retry=(today+timedelta(days=1)).isoformat()
        if len(kinds)==1:signal=next(iter(kinds))
        elif kinds<={'列表可读','边界候选'}:signal='列表可读'
        else:signal='当日冲突'
        hashes={r['证据摘要'] for r in rows}
        if signal=='受阻' and any(len(blocks[day,h])>1 for h in hashes):signal='跨站受阻'
        recent=recent or signal
        if age>90:break
        observed+=1
        # Repeated content never supplies independent evidence of a healthy source.
        score=_learn_weight.get(signal,0)
        if not score or not hashes-seen:continue
        seen.update(hashes)
        weight=2.0**(-age/21.)
        weighted+=score*weight
        volume+=weight
        used+=1
        if age<=30:
            good+=score>0
            lost+=signal=='失链'
    quality=round(50+50*weighted/(2+volume))
    if retry:tip='遵守限流提示'
    elif not observed:tip='复测过期入口' if days else '冷启动探索'
    elif recent=='失链' and lost>=3 and not good:tip='建议复核停用'
    elif recent=='失链':tip='追查栏目迁移'
    elif recent in ('跨站受阻','受阻'):tip='核网络与访问条件'
    elif recent in ('服务异常','暂缓'):tip='稍后重试'
    elif recent=='动态壳':tip='核渲染后列表'
    elif recent=='单篇':tip='反查所属栏目'
    elif recent in ('当日冲突','待核','跳转'):tip='核落地与冲突'
    elif good>=3 and not lost and quality>=60:tip='优先复核'
    else:tip='继续取样'
    return dict(zip(_learn_head[4:],[observed,used,good,lost,max(days,default=''),recent,quality,retry,tip]))


def _learn_stopped(state,area,group):
    regions={'/'.join(area.split('/')[:i]) for i in range(1,area.count('/')+2)}
    return {u for (z,g,u),item in state['导航'].items()
            if z in regions and g in ('通用',group) and item['状态']=='停用'}


def _learn_adjust(info,state,index,today):
    area=info['地区']
    result={**info,'路线':[],'允许据此结案':False,'允许自动维护':False,'排序日期':today.isoformat()}
    cold=_learn_score({}, {}, today)
    throttled={url for (_,_,url),stats in index.items() if stats['最早复查日']}
    for route in info['路线']:
        group=route['检索组'];options=[];hold=[]
        stopped=_learn_stopped(state,area,group)
        def blocked(url):
            return any(url==root or url.startswith(root.rstrip('/')+'/') for root in stopped)
        for src in route['本级入口']:
            url=src['入口']
            if blocked(url):continue
            if url in throttled:
                hold.append(url)
                continue
            stats=index.get((area,group,url),cold)
            options.append({**src,**stats,'原排序分':src['排序分'],
                            '排序分':src['排序分']+stats['导航质量']-50,'探索位':False})
        options.sort(key=lambda x:(x['状态']!='启用',-x['排序分'],x['入口']))
        # Preserve the top hit, then rotate one untested route after enabled entries.
        fresh=[x for x in options if x['状态']!='启用' and not x['近90天观测日']]
        if fresh and any(x['近90天观测日'] for x in options):
            one=fresh[today.toordinal()%len(fresh)]
            pos=max(1,sum(x['状态']=='启用' for x in options))
            if options.index(one)>pos:options.remove(one);options.insert(pos,one)
            one['探索位']=True
        parent=[]
        for v in route['上级站群导航']:
            if blocked(v['入口']):continue
            if v['入口'] in throttled:hold.append(v['入口'])
            else:parent.append(v)
        result['路线'].append({**route,'本级入口':options,'需发现属地入口':not options,
            '需实测入口':not any(x['状态']=='启用' for x in options),
            '上级站群导航':parent,'限流暂缓入口':sorted(set(hold))})
    return result


def _learn_apply(info,state,feedback):
    today=_board_time().date()
    rows,counts=_learn_merge(_learn_files(feedback),today)
    return {**_learn_adjust(info,state,_learn_index(rows,today),today),'反馈统计':counts}


def _learn_demo(today):
    from datetime import timedelta
    area='示例省/演示市'
    state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
    events=[]
    for tag,kind in [('a','失链'),('b','边界候选'),('c','受阻'),('d',''),('e','列表可读')]:
        url='https://'+tag+'.example.gov.cn/'
        state['导航'][area,'通用',url]=dict(状态='停用' if tag=='e' else '候选',来源类别='门户',优先级='P1')
        if kind:
            for age in range(3):
                day=(today-timedelta(days=age)).isoformat()
                events.append(_learn_row(area,'X2',url,day,kind,_fp([tag,day]),'演练'))
    return state,area,events+events[:1]


def _learn_run(a):
    now=_board_time();today=now.date();demo=a.action=='demo'
    state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
    plan=None
    if demo:
        today=date(2025,1,20)
        state,area,events=_learn_demo(today)
        groups=['X2']
    if a.action in ('observe','rank'):
        area=_catalog(a.year)[1].get(a.code)
        _board_check(area and a.code not in _CAT_OUT,'请用全国底册内有效排程代码')
    if a.action=='observe':
        _board_check(not a.day or (iso(a.day) and iso(a.day)<=today),'观察日须为非未来的公历日期')
        events=[]
        _board_check(1<=len(a.report)+len(a.http)<=500,'请提供 1 至 500 份页面核查或 HTTP 记录')
        for path,is_http in [(p,False) for p in a.report]+[(p,True) for p in a.http]:
            try:
                obj=_learn_read(path)
                _board_check(is_http==('状态码' in obj),'来源类型不符')
                signal=_learn_signal(obj,a.day,now)
                events.append(_learn_row(area,a.group,*signal))
            except (OverflowError,ValueError,KeyError,TypeError,AttributeError,IndexError):
                raise ValueError('反馈来源不合规，检查核查结果、实测日、HTTP 记录和时区。禁止导入演练') from None
    elif not demo:events=_learn_files(a.feedback)
    rows,counts=_learn_merge(events,today,demo)
    index=_learn_index(rows,today)
    if a.action=='rank':
        groups=a.group
        _board_check(bool(a.sheet)==bool(a.table_id),'总表快照和表标识必须一起提供')
        if a.sheet:
            state=_board_state(board_read(_guard_path(a.sheet)),a.table_id)
            _,node=_collab_home(readonly=True)
            _board_check(node in state['人员'].values(),'只允许本机已登记成员核对团队导航')
    summary={**counts,'观察入口组':len(index),'虚构示例':demo,'总表已更改':False,'允许自动维护':False,'允许据此结案':False}
    suggestions=[]
    if demo or a.action=='rank':
        plan=_learn_adjust(_guide_plan(state,area,groups),state,index,today)
        plan['区划年份']=None if demo else a.year
        plan['虚构示例']=demo
        plan['已参考团队总表']=not demo and bool(a.sheet)
        choices=[];stops=0
        for route in plan['路线']:
            group=route['检索组']
            urls={r['入口']:r['状态'] for r in route['本级入口']}
            stopped=_learn_stopped(state,area,group)
            urls.update({u:'限流暂缓' for u in route['限流暂缓入口']})
            for (z,g,url),stats in index.items():
                if (z,g)!=(area,group):continue
                if any(url==p or url.startswith(p.rstrip('/')+'/') for p in stopped):
                    stops+=1
                    continue
                choices.append([z,g,url,urls.get(url,'站外待核'),*stats.values()])
                if (not demo and url not in urls and stats['建议']=='优先复核' and
                    not any((z,k,url) in state['导航'] for k in ('通用',g))):
                    suggestions.append([z,g,'其他',url,'P2','候选','',url,'0'])
        summary.update(本级参评=len(choices),停用排除=stops,增补候选=len(suggestions),
                       已参考团队总表=plan['已参考团队总表'],地区=area,
                       路线用途='演练' if demo else '对照最新总表后使用' if a.sheet else '仅离线预览，未核对团队停用')
    else:
        choices=[[*key,'未核团队状态',*stats.values()] for key,stats in index.items()]
    summary.update(复核建议=dict(Counter(x[-1] for x in choices)))
    a.out.mkdir(parents=True,exist_ok=False)
    _catalog_csv(a.out/'反馈.csv',_learn_fields,(r.values() for r in rows))
    _catalog_csv(a.out/'复查建议.csv',_learn_head,choices)
    if plan:
        write(a.out/'下一轮路线.json',plan)
        if not demo:_catalog_csv(a.out/'候选增补.csv',_GUIDE_FIELDS,suggestions)
    write(a.out/'导航诊断.json',summary)
    return summary
