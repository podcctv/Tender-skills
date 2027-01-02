# 1.15: only fetch reads the network. Review and patrol use verified local bytes.
_collect_schema='policy-collection-1'
_collect_kinds=('导航','采购','公告列表','原件','政府采购')


def _collect_parser(sub):
    modes=sub.add_parser('collect',help='公开取证、采购配对、入口学习与增量复盘').add_subparsers(dest='action',required=True)
    for name in ('selftest','demo','fetch','stage','review','batch','verify'):
        p=modes.add_parser(name)
        if name in ('demo','fetch','stage'):p.add_argument('--out',type=Path,required=True)
        if name in ('review','batch','verify'):p.add_argument('--store',type=Path,required=True)
        if name in ('fetch','review','stage'):p.add_argument('--input',type=Path,required=True)
        if name=='stage':p.add_argument('folder',type=Path)
        if name=='batch':
            p.add_argument('folder',type=Path)
            p.add_argument('--code',required=True)


def _collect_path(path):
    # Reject traversal before resolving. Check every ancestor, including on Windows.
    p=Path(path)
    _board_check('..' not in p.parts and not str(p).startswith(('//','\\\\')),'使用本地目录，不经共享路径或上级目录')
    return _pulse_path(p)


def _collect_scope(code,year,sim=False):
    _board_check(type(year) is int and isinstance(code,str) and year in range(2023,2027)
                 and (code=='999999' if sim else code in _catalog(year)[1] and code not in _CAT_OUT),'区划代码或底册年份不符')
    return dict(地区代码=code,区划年份=year,虚构示例=sim)


def _collect_url(item,sim=False):
    kind,url,code,group=(item[k] for k in ('kind','url','code','group'))
    check=_board_check
    check(kind in _collect_kinds and group in _guide_terms() and isinstance(url,str) and len(url)<=448,'地址、组别或类型不合规')
    if kind=='政府采购':
        check(group=='Q-E06' and _govproc_url(url,sim) and (sim or code.startswith(_govproc_hosts[urlsplit(url).netloc][1])),
              '仅支持在册对应地区的公开采购公告，须 Q-E06')
        return url
    if kind in ('采购','公告列表'):
        site=r'example\.org' if sim else r'(?:www\.)?sxcfjt\.net'
        tail=r'detail\.html\?id=[1-9][0-9]{0,9}' if kind=='采购' else r'index\.html'
        check(code==('999999' if sim else '330600') and group=='Q-E06' and
              re.fullmatch('https://'+site+r'/notice/'+tail,url),'只接受对应地区和检索组的公开采购详情或列表')
        return url.replace('://sxcfjt.net/', '://www.sxcfjt.net/')
    check(_learn_allowed(url) and (sim or '.example.gov.cn/' not in url and 'https://example.gov.cn/' not in url),
          '仅接收无私有参数的正式政务稳定网址')
    return url


def _collect_record(root,obj,sim=False):
    mandatory=set('code group kind url status time path sha256 size'.split())
    optional=set('id final_url exit origin_verified network ctype elapsed_s title'.split())
    check=_board_check
    check(isinstance(obj,dict) and mandatory<=obj.keys()<=mandatory|optional,'观察项字段不符，勿加入请求头、凭据和个人资料')
    url=_collect_url(obj,sim)
    raw=obj['url']
    check(type(obj['status']) is int and 100<=obj['status']<=599 and type(obj.get('exit',0)) is int and
          obj.get('exit',0)==0 and obj.get('network','ok') in ('ok','direct') and
          type(obj.get('origin_verified',False)) is bool,'HTTP 或传输记录待核')
    check(obj.get('final_url',raw)==raw,'跳转不能视作原地址的完整响应，核对最终来源后单独登记')
    day=_learn_day(obj['time'],_board_time())
    cap=(32 if obj['kind']=='原件' else 8)*1024**2
    check(type(obj['size']) is int and 0<obj['size']<=cap and isinstance(obj['sha256'],str)
          and re.fullmatch('[a-f0-9]{64}',obj['sha256']),'文件超限、大小或摘要不合规')
    rel=obj['path']
    check(isinstance(rel,str) and not rel.startswith(('/','\\')) and '..' not in re.split(r'[\\/]',rel)
          and ':' not in rel,'证据须为目录内相对路径')
    path=_guard_path(_collect_path(root/rel.replace('\\','/')))
    check(path.is_relative_to(root) and path.stat().st_size==obj['size'],'原件路径或字节数不符')
    facts=file_facts(root,rel)
    check(facts['摘要值']==obj['sha256'],'证据摘要不符，请核实原件')
    content=path.read_bytes()
    check(hashlib.sha256(content).hexdigest()==obj['sha256'],'复核期间原件变化')
    return dict(id='D'+_fp(url)[:24],code=obj['code'],group=obj['group'],kind=obj['kind'],
                url=raw,final_url=raw,time=obj['time'],status=obj['status'],size=len(content),
                sha256=obj['sha256'],origin_verified=obj.get('origin_verified',False),content=content,day=day)


def _collect_input(path,sim=False):
    data=_learn_read(_collect_path(path))
    _board_check(isinstance(data,dict) and set(data)=={'code','year','items'} and
                 isinstance(data['items'],list) and 1<=len(data['items'])<=500,'输入须为单地区 1 至 500 项取证清单')
    scope=_collect_scope(data['code'],data['year'],sim)
    root=_collect_path(path).parent
    rows=[];size=0
    for item in data['items']:
        _board_check(item.get('code',data['code'])==data['code'],'同一库不得混合地区')
        x=_collect_record(root,{**item,'code':data['code']},sim)
        size+=x['size']
        _board_check(size<=128*1024**2,'单轮证据超出 128 MiB，请按地区分段')
        rows.append(x)
    return scope,rows


def _collect_journal(folder,code,marker=None):
    folder=_collect_path(folder)
    plan=read(_guard_path(folder/'plan.json'))
    _board_check(not read(_guard_path(folder/'results.json')).get('演练') and not plan.get('演练'),'演练批次不得进入真实采集库')
    scope=_collect_scope(code,2026)
    area=_catalog(2026)[1][code]
    tasks={'检索日志:'+t['任务号']:t['检索组'] for t in plan['地区与检索组'] if t['地区']==area}
    _board_check(tasks and plan['范围号']==digest({k:v for k,v in plan.items() if k!='范围号'}),'批次地区或范围不符')
    log=read(_guard_path(_collect_path(folder/'续查'/'任务进度.json')))
    _board_check(log['范围号']==plan['范围号'] and (not marker or marker==log['快照号']),'断点变化，保留历史')
    items=[]
    for task,records in log['尝试记录'].items():
        if task not in tasks:continue
        for a in records:
            if '采集类型' not in a:continue
            _board_check(a.get('采集摘要',a['摘要值'])==a['摘要值'] and a['编号']==task and a['记录号']==digest({k:v for k,v in a.items() if k not in ('记录号','登记时间')}),
                         '采集尝试记录已变')
            items.append(dict(code=code,group=tasks[task],kind=a['采集类型'],url=a['网址'],final_url=a.get('最终网址',a['网址']),
                        status=a['HTTP'],time=a['抓取时间'],sha256=a['摘要值'],size=a['响应字节数'],path=a['证据'],
                        origin_verified=a.get('源站已核',False)))
    return scope,items,log['快照号']


def _collect_from_batch(folder,code,marker=None,processed=()):
    scope,items,_=_collect_journal(folder,code,marker)
    latest={};nav=[]
    # Keep all navigation signals. Purchase/OCR versions use the latest actual response per source.
    for item in items:
        if item['kind']=='导航':
            if _fp(item) not in processed:nav.append(item)
            continue
        k=(_collect_url(item),item['group'],item['kind'])
        prior=latest.get(k)
        stamp=_board_deadline(item['time'])
        if prior and _board_deadline(prior['time'])==stamp:
            _board_check(prior['sha256']==item['sha256'] and prior['status']==item['status'],'同一时刻原件冲突')
        if not prior or _board_deadline(prior['time'])<stamp:latest[k]=item
    ordered=nav+list(latest.values())
    _board_check(len(ordered)<=500 and sum(i['size'] for i in ordered)<=128*1024**2,'大批次请按组单独复盘')
    return scope,[_collect_record(folder,item) for item in ordered]


def _collect_listing(raw):
    from html.parser import HTMLParser
    class Index(HTMLParser):
        def __init__(self):
            super().__init__()
            self.keys=set()
        def handle_starttag(self,tag,attrs):
            if tag!='a':return
            link=dict(attrs).get('href') or ''
            m=re.fullmatch(r'(?:(?:https://(?:www\.)?sxcfjt\.net)?/notice/|(?:\./)?)detail\.html\?id=([1-9][0-9]{0,9})',link)
            if m:self.keys.add(m[1])
    idx=Index()
    idx.feed(raw.decode('utf-8-sig'));idx.close()
    return idx.keys


def _collect_analyze(rows,previous,sim,bounds):
    details={};listing=set();problems=[];log=[];gov={}
    for x in rows:
        k=x['id'];kind=x['kind']
        record={key:v for key,v in x.items() if key not in ('content','day')}
        log.append(record)
        if x['status']!=200:
            record['处置']='HTTP受阻或异常，仅保留响应证据'
            continue
        if kind=='导航':
            record['处置']='单独核入口信号';continue
        if kind=='原件':
            body=x['content']
            suffix=Path(urlsplit(x['url']).path).suffix or '.html'
            if _content_warning(dict(路径='item'+suffix,大小=len(body)),body[:65536],body[-65557:]):
                problems.append([k,'原件内容待核'])
            record['处置']='只核对回读字节，另核正文和效力'
            continue
        try:
            if kind=='政府采购':
                event=_govproc_read(x['content'],x['url'],x['code'],sim)
                _board_check(event['id']==k and event['date']<=x['day'] and
                    (not bounds or bounds[0]<=event['date']<=bounds[1]),'公告时点或范围待核')
                _pulse_private(event)
                gov[k]=event
                record['处置']='地方结果表已解析待核' if event.get('unverified') else '政府采购已解析'
                continue
            if kind=='公告列表':
                hits=_collect_listing(x['content'])
                _board_check(hits,'列表未读出详情')
                listing.update(hits);record['处置']='当前列表，不推断历史完整';continue
            n=_notice_parse(k,x['content'])
            _board_check(n['date']<=x['day'],'公告发布日期晚于抓取日')
            if bounds and not bounds[0]<=n['date']<=bounds[1]:
                problems.append([k,'公告超出任务窗口']);record['处置']='范围外，不并入';continue
            n['url']=_collect_url(x,sim)
            details[k]=_tracking_record(n)
            record['处置']='纳入采购对照' if n['related'] else '未明确低空标的'
        except (ValueError,IndexError,KeyError,AttributeError,TypeError,OverflowError,AssertionError,RecursionError):
            problems.append([k,'正文或采购模板待核']);record['处置']='保留原件，按单件复核'
    touched=any(i['kind']=='采购' for i in rows)
    track=_tracking_plan(list(details.values()),previous) if touched or previous is None else previous
    known={v['url'].split('=')[-1]:v['id'] for v in track['records'].values() if v['related']}
    hidden=sorted(k for num,k in known.items() if num not in listing) if listing else []
    compare=dict(已见详情数=len(listing),历史目标数=len(known),未在当前列表出现=hidden,有可读列表=bool(listing),
                 建议='按项目全称、主体、编号和原始地址交叉追查' if hidden else '核栏目、时间边界和附件',
                 末页确认=False,允许据此结案=False)
    return track,log,problems,compare,touched,gov


def _collect_manifest(root):
    entries={}
    for p in sorted(root.rglob('*')):
        _collect_path(p)
        if p.is_dir():continue
        if p==root/'manifest.json':continue
        entries[p.relative_to(root).as_posix()]=hashlib.sha256(_guard_path(p).read_bytes()).hexdigest()
    return entries


def _collect_open(store,head,deep=False):
    first=None;visited=set()
    while head:
        check=_board_check
        check(re.fullmatch('[a-f0-9]{64}',head) and head not in visited,'采集快照引用不符')
        visited.add(head)
        dest=_collect_path(store/'快照'/head)
        meta=read(_guard_path(dest/'manifest.json'))
        check(_fp(meta)==head and meta['格式']==_collect_schema and meta['文件']==_collect_manifest(dest),'历史采集快照受损，停用本地反馈，保留现场')
        if not first:
            first=dest,meta
        check(first[1]['范围']==meta['范围'],'采集快照混用地区或演练')
        head=meta['上期']
        if not deep:break
    return first,len(visited)


def _collect_receipt(dest,head,mode,depth=None):
    report=read(_guard_path(dest/'复盘.json'))
    new=mode in ('初始基线','新增快照')
    info=dict(状态=mode,快照=head,目录=str(dest),虚构示例=report['虚构示例'],本次新增建议=report['新增建议'] if new else 0,
              本次新增反馈=report['学习']['新增反馈'] if new else 0,汇总=report,允许自动验收=False,总表已更改=False)
    if depth is not None:info['快照数']=depth
    return info


def _collect_stamps(rows,prior=None):
    # An older A must never retire a newer B merely because A was replayed in a later file.
    stamps=dict(prior or {})
    for entry in sorted(rows,key=lambda v:_board_deadline(v['time'])):
        key=_fp([entry['id'],entry['group'],entry['kind']])
        old=stamps.get(key)
        new=[entry['time'],entry['status'],entry['sha256']]
        if old:
            delta=_board_deadline(new[0])-_board_deadline(old[0])
            _board_check(delta.total_seconds()>0 or (not delta and new[1:]==old[1:]),'同址记录倒序或同一时点响应冲突，请另库回放')
        stamps[key]=new
    return stamps


def _collect_refresh(store,source,bounds=None,origin='手工复盘',journal=None):
    store=_collect_path(store)
    store.mkdir(mode=0o700,parents=True,exist_ok=True)
    _board_check(all(p.name in ('.pulse.lock','快照','latest.json') or p.name.startswith('.collect-')
                     for p in store.iterdir()),'请指定独立的采集分析库')
    with _pulse_lock(store):
        shelf=_collect_path(store/'快照');shelf.mkdir(mode=0o700,exist_ok=True)
        old=_pulse_head(store)
        (prior,depth)=_collect_open(store,old)
        if prior:depth=prior[1]['期数']
        def load():
            scope,rows=source()
            _board_check(rows and type(rows) is list,'没有带真实响应信息的采集记录')
            for r in rows:
                _board_check(r['code']==scope['地区代码'],'区划不符')
            rows.sort(key=lambda x:(x['time'],x['id'],x['group'],x['sha256']))
            identity=[{k:v for k,v in r.items() if k!='content'} for r in rows]
            _board_check(len({_fp(i) for i in identity})==len(identity),'输入含重复观察，先按原记录去重')
            docs=[x['id'] for x in rows if x['kind'] in ('采购','公告列表','政府采购')]
            _board_check(len(set(docs))==len(docs),'同一原址仅传一份最新响应，旧版另存')
            fingerprint=[scope,identity,bounds,origin,journal]
            if any(v['kind']=='政府采购' and _govproc_award_url(v['url']) for v in rows):
                fingerprint.append(_govproc_award_adapter)
            return scope,rows,_fp(fingerprint)
        scope,rows,source_key=load()
        sim=scope['虚构示例'];day=max(x['day'] for x in rows)
        prev=None;feedback=[];last={}
        if old:
            dest,meta=prior
            _board_check(meta['范围']==scope and meta['归属']==origin and meta['窗口']==bounds,'批次归属、地区、底册或演练不符，请分库')
            _board_check(day>=meta['日期'],'不允许早于上期的观测覆盖，历史回放请另建库')
            last=read(_guard_path(dest/'观测时序.json'))
            if journal:_board_check(meta['日志']==journal['前序'],'并发复盘导致增量基线变更，请重读')
            if meta['来源']==source_key:
                return _collect_receipt(dest,old,'复用',depth)
            prev=read(_guard_path(dest/'采购增量.json'))
            f=dest/'学习'/'反馈.csv'
            if f.exists():feedback.append(f)
        stamps=_collect_stamps(rows,last)
        track,logs,problems,compare,touched,gov=_collect_analyze(rows,prev,sim,bounds)
        prior_gov=read(_guard_path(dest/'政府采购.json')) if old and '政府采购.json' in meta['文件'] else None
        observed={x['id'] for x in rows if x['kind']=='政府采购'}
        proc=_radar_combine(gov,prior_gov,bool(observed),track,scope,observed-set(gov))
        with tempfile.TemporaryDirectory(prefix='.collect-',dir=store) as tmp:
            root=Path(tmp)/'snapshot';root.mkdir(mode=0o700)
            learning=_feedback_process(rows,feedback,root/'学习',scope['区划年份'],day,simulate=sim)
            summary=dict(**scope,日期=day,观察数=len(logs),响应200=sum(x['status']==200 for x in logs),
                 原件待核=problems,学习=learning,采购已计算=touched,已解析公告=sum(x['处置'] in ('纳入采购对照','未明确低空标的') for x in logs),
                 低空公告=sum(x['处置']=='纳入采购对照' for x in logs),历史项目=len(track['历史关联']),
                 本轮配对=len(track['本轮配对']) if touched else None,列表核对=compare,
                 新增建议=len(track['新建议']) if touched else 0,待跟踪=len(track['复核建议']),
                 允许自动维护=False,允许自动派单=False,允许自动归档=False,允许据此结案=False)
            summary.update(政府采购本期解析数=len(gov),政府采购未解析数=len(proc['未解析']),政府采购项目数=len(proc['项目']),
                           政府采购待核项目数=sum(x['status']=='待核' for x in proc['项目']))
            if any(v.get('unverified') for v in gov.values()):
                summary['政府采购本期表格待核数']=sum(bool(v.get('unverified')) for v in gov.values())
            write(root/'政府采购.json',proc)
            write(root/'观测时序.json',stamps)
            signals=read(root/'学习'/'逐项处理.json')
            invalid=[row for row in logs if row['kind']=='导航']
            summary['异常定位']={'原件':sorted([[key,why,next(v['sha256'] for v in logs if v['id']==key)] for key,why in problems]),
                                  '入口':sorted([_fp(invalid[i]) for i,v in enumerate(signals) if not v['纳入学习']]),
                                  '列表':compare['未在当前列表出现']}
            for key,item in [('复盘',summary),('采购增量',track),('响应索引',logs)]:
                _pulse_private(item)
                write(root/(key+'.json'),item)
            _collectview_report(root,summary,track)
            manifest=dict(格式=_collect_schema,日期=day,归属=origin,期数=depth+1,日志=journal['当前'] if journal else None,窗口=bounds,范围=scope,来源=source_key,上期=old,文件=_collect_manifest(root))
            head=_fp(manifest);write(root/'manifest.json',manifest)
            tmpref=Path(tmp)/'latest.json';write(tmpref,dict(快照=head))
            del rows
            _board_check(load()[2]==source_key and _pulse_head(store)==old,'采集输入或上期发生变化，保留原快照')
            if old:_collect_open(store,old)
            dest=_collect_path(shelf/head)
            _board_check(all(f.name==head or old for f in shelf.iterdir()),'历史入口缺失，请先恢复')
            if not dest.exists():root.rename(dest)
            _collect_open(store,head)
            os.replace(tmpref,store/'latest.json')
        return _collect_receipt(dest,head,'新增快照' if old else '初始基线',depth+1)



def _collect_patrol(action,root,binding,job,result):
    """No outbound activity or grants here. Load only this device, assignment and batch."""
    if (action not in ('tick','resume','checkpoint') or not result.get('快照号') or
        result.get('断点状态') not in ('已登记','复用原批次') or
        result.get('窗口核对',{}).get('窗口不足')):return
    try:
        code=next((k for k,v in _catalog(2026)[1].items() if v==job['地区'] and k not in _CAT_OUT),None)
        if not code:return
        folder=Path(result['批次目录'])
        batch=result['范围号']
        slot=_fp([_auto_scope(binding),job['任务号'],job['轮次'],batch,code])
        store=_collect_path(root/'collection'/slot[:24])
        changed=False
        _,items,_=_collect_journal(folder,code,result['快照号'])
        if not items and not store.exists():return
        stamp=dict(尝试摘要=_fp(items),已学=sorted({_fp(v) for v in items if v['kind']=='导航'}))
        prior=None
        if store.exists():
            prev,_=_collect_open(store,_pulse_head(store))
            if prev:
                _board_check(prev[1]['归属']==slot and prev[1]['范围']==_collect_scope(code,2026),'旧复盘范围不符')
                prior=prev[1]['日志']
        if action=='checkpoint' and prior!=stamp:
            if items:
                plan=read(folder/'plan.json')
                bounds=[plan['开始'],plan['基准日']]
                done=set((prior or {}).get('已学',[]))
                _board_check(done<=set(stamp['已学']),'旧入口采集记录丢失')
                def source():
                    values=_collect_from_batch(folder,code,result['快照号'],done)
                    _board_check(_fp(_collect_journal(folder,code,result['快照号'])[1])==stamp['尝试摘要'],'采集期间断点变化')
                    return values
                receipt=_collect_refresh(store,source,bounds,slot,dict(前序=prior,当前=stamp))
                changed=receipt['状态']!='复用'
        _board_check(store.exists(),'等待 checkpoint 登记采集反馈')
        head=_pulse_head(store)
        current,_=_collect_open(store,head)
        _board_check(current and current[1]['日志']==stamp and current[1]['归属']==slot and current[1]['范围']==_collect_scope(code,2026),'本地复盘归属不符')
        dest=current[0];summary=read(_guard_path(dest/'复盘.json'))
        track=read(_guard_path(dest/'采购增量.json'))
        _tracking_prior(track)
        advice=track['复核建议']
        result['采集复盘']=dict(快照=head,本次新快照=changed,复盘目录=str(dest),反馈已加载=False,
            本次新增建议=summary['新增建议'] if changed else 0,累计反馈=summary['学习']['累计反馈'],
            问题指纹={k:_fp(v) for k,v in summary['异常定位'].items()},待跟踪=len(advice),优先复查=advice[:5],当前列表未见=len(summary['列表核对']['未在当前列表出现']),
            待核原件数=len(summary['原件待核']),入口待核数=summary['学习']['仅保留线索'],
            允许据此结案=False,允许自动派单=False,允许自动维护=False,允许自动归档=False)
        try:
            if '政府采购.json' in current[1]['文件']:
                proc=read(_guard_path(dest/'政府采购.json'))
            else:
                proc=_radar_combine({},None,False,track,current[1]['范围'])
            if proc.get('未解析'):
                result['预警提醒']='存在未解析政府采购页，保留原件并核对更正、终止和适用范围'
            if proc['预警输入']:
                _board_check(_pulse_head(store)==head,'采集库已变化')
                result['主动预警']=_radar_generate(root/'radar'/slot[:24],proc['预警输入'],_board_time().date().isoformat(),
                                            False,slot,head,current[1]['期数'])
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
            result['预警提醒']='预警快照待核，保留上期，禁止以空预警推定没有商机'
        feedback=dest/'学习'/'反馈.csv'
        if feedback.exists():return feedback
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError,RecursionError,OverflowError,csv.Error):
        result['复盘提醒']='未应用本地增量，先核原件摘要、断点与快照。保留原待办，禁止据此跳过或结案'


def _collect_incidents(result):
    info=result.get('采集复盘',{})
    for code,flag,note in (
        ('COLLECT_RECHECK',result.get('复盘提醒'),'采集复盘未通过，保留原批次与前次反馈'),
        ('COLLECT_NOTICE',info.get('待核原件数'),'采购模板、正文、时点或原件待核'),
        ('COLLECT_ROUTE',info.get('入口待核数'),'入口反馈未采信，核对来源与访问条件'),
        ('COLLECT_LIST_GAP',info.get('当前列表未见'),'当前列表未覆盖已知详情，保留检索缺口')):
        if flag:
            group={'COLLECT_NOTICE':'原件','COLLECT_ROUTE':'入口','COLLECT_LIST_GAP':'列表'}.get(code)
            key=info['问题指纹'][group] if group else result.get('快照号')
            yield dict(事件号='observe-'+_fp([key,code]),环节='检索',类别='异常',代码=code,摘要=note,
                       位置='本地复盘 '+str(flag if group else 1)+'项 '+str(key)[:10],下一步='按实际范围核对采集记录与官方来源，保留原证据')


def _collect_demo(root):
    root.mkdir(parents=True,exist_ok=False,mode=0o700)
    entries=[];day='2026-10-01'
    for notice,content in _notice_samples().items():
        entries.append(dict(kind='采购',code='999999',group='Q-E06',status=200,time=day+'T08:00:00+08:00',
                   url='https://example.org/notice/detail.html?id='+notice[1:],content=content))
    entries.append(dict(kind='公告列表',code='999999',group='Q-E06',status=200,time=day+'T08:00:00+08:00',
               url='https://example.org/notice/index.html',content=b'<html><a href="detail.html?id=9">example</a></html>'))
    entries.extend(_feedback_samples(day))
    for i,entry in enumerate(entries):
        raw=entry.pop('content');entry.update(size=len(raw),sha256=hashlib.sha256(raw).hexdigest(),path=f'demo{i}.html')
        (root/entry['path']).write_bytes(raw)
    spec=root/'演练清单.json'
    write(spec,dict(code='999999',year=2026,items=entries))
    load=lambda:_collect_input(spec,True)
    receipt=_collect_refresh(root/'分析库',load)
    repeat=_collect_refresh(root/'分析库',load)
    receipt.update(重复快照相同=receipt['快照']==repeat['快照'],重放新增建议=repeat['本次新增建议'])
    return receipt


def _collect_run(a):
    if a.action=='selftest':
        with tempfile.TemporaryDirectory() as t:
            receipt=_collect_demo(Path(t)/'demo')
            d=receipt['汇总']
            _board_check(receipt['重复快照相同'] and not receipt['重放新增建议'] and
                         d['低空公告']==5 and d['历史项目']==3 and d['本轮配对']==2 and
                         d['学习']['累计反馈']==2 and len(d['列表核对']['未在当前列表出现'])==5,'实采流程虚构回放异常')
            return dict(状态='通过',虚构示例=True,已联网=False,公告=_notice_selftest(),增量=_tracking_selftest(),
                        反馈=_feedback_selftest(),重放新增建议=0,允许据此结案=False)
    if a.action=='demo':return _collect_demo(_collect_path(a.out))
    if a.action=='stage':return _collect_stage(a.folder,a.input,a.out)
    store=_collect_path(a.store)
    if a.action=='verify':
        head=_pulse_head(store)
        _board_check(head,'没有完整采集快照')
        current,depth=_collect_open(store,head,True)
        _board_check(_pulse_head(store)==head,'核验过程中快照发生变化')
        return _collect_receipt(current[0],head,'已核对本地快照链',depth)
    if a.action=='batch':
        folder=_collect_path(a.folder)
        _board_check(not store.is_relative_to(folder) and not folder.is_relative_to(store),'采集库和原批次必须分开')
        snap=_efficiency_snapshot(folder)
        _board_check(not snap['演练'],'虚构批次不得接入实测')
        plan=read(folder/'plan.json')
        return _collect_refresh(store,lambda:_collect_from_batch(folder,a.code,snap['快照号']),
                                [plan['开始'],plan['基准日']],plan['范围号'])
    spec=_collect_path(a.input)
    _board_check(not spec.is_relative_to(store),'复盘输入不得位于分析库内')
    return _collect_refresh(store,lambda:_collect_input(spec))



def _collect_stage(folder,source,target):
    """Propose a next --record input. Never change the journal, board, controls or audit outcome."""
    folder=_collect_path(folder);source=_collect_path(source);target=_collect_path(target)
    check=_board_check
    check(source.is_relative_to(folder) and target.is_relative_to(folder)
          and target.parent==source.parent and target.name=='尝试草稿.json'
          and source.parent!=folder and source.relative_to(folder).parts[0] in ('logs','evidence'),
          '清单和新建的尝试草稿.json 须在批次内同一独立日志或证据子目录')
    fingerprint=_fp(_learn_read(source))
    scope,rows=_collect_input(source)
    plan=read(_guard_path(folder/'plan.json'))
    data=read(_guard_path(folder/'results.json'))
    check(scope['区划年份']==2026 and not data.get('演练') and plan['范围号']==data['范围号']==
          digest({k:v for k,v in plan.items() if k!='范围号'}),'只处理 2026 底册和一致的实测批次')
    place=_catalog(2026)[1][scope['地区代码']]
    logs=read(_guard_path(_collect_path(folder/'续查'/'任务进度.json')))
    check(logs['范围号']==plan['范围号'],'原断点不符')
    tasks={t['检索组']:'检索日志:'+t['任务号'] for t in plan['地区与检索组'] if t['地区']==place}
    report=audit(plan,data,folder)
    jobs={j['编号']:j for j in report['待办']}
    items=_learn_read(source)['items'];seen=set()
    for records in logs['尝试记录'].values():
        for attempt in records:
            if '采集类型' in attempt:
                seen.add((attempt['编号'],attempt['网址'],attempt['抓取时间'],attempt['摘要值']))
    skip=[];entries=[]
    for index,(entry,x) in enumerate(zip(items,rows),1):
        group=x['group'];key=tasks.get(group)
        if not key or key not in jobs or jobs[key].get('未核子任务'):
            skip.append([index,'未匹配本级待办或须先核对具体子栏目']);continue
        token=(key,x['url'],x['time'],x['sha256'])
        if token in seen:
            skip.append([index,'已有同次观察']);continue
        seen.add(token)
        blocked=x['status']!=200
        rel=(source.parent/entry['path'].replace('\\','/')).relative_to(folder).as_posix()
        check(file_facts(folder,rel)['摘要值']==x['sha256'],'原件变化，请重新核对')
        entries.append(dict(编号=key,方法='公开'+x['kind'],网址=x['url'],结果='受阻' if blocked else '响应待核',
                原因='HTTP '+str(x['status'])+(' 访问待核' if blocked else ' 已取得响应，业务进展待核'),
                下一步='核对来源与访问条件' if blocked else '核对正文、附件、关联及栏目边界',
                证据=rel,采集类型=x['kind'],抓取时间=x['time'],响应字节数=x['size'],HTTP=x['status'],
                采集摘要=x['sha256'],最终网址=x['final_url'],源站已核=x['origin_verified']))
    check(_fp(_learn_read(source))==fingerprint and len(rows)==len(items),'清单变化，停止生成')
    if entries:write(target,dict(范围号=plan['范围号'],记录=entries))
    return dict(待核草稿数=len(entries),未纳入=skip,已登记尝试=False,允许据此结案=False,总表已更改=False,
                草稿相对路径=target.relative_to(folder).as_posix() if entries else None)



def _collect_check_attempt(folder,plan,entry,proof):
    """Never commit a malformed typed observation into the append-only attempt history."""
    check=_board_check
    try:
        task,=[t for t in plan['地区与检索组'] if '检索日志:'+t['任务号']==entry['编号']]
        code,=[k for k,v in _catalog(2026)[1].items() if v==task['地区'] and k not in _CAT_OUT]
        check(entry.get('采集摘要',proof['摘要值'])==proof['摘要值'] and entry['响应字节数']==proof['大小'],
              '采集原件与草稿不符')
        status=entry['HTTP']
        check(status==200 or entry['结果']=='受阻','异常响应仅作受阻证据')
        _collect_record(_collect_path(folder),dict(code=code,group=task['检索组'],url=entry['网址'],
                       kind=entry['采集类型'],time=entry['抓取时间'],status=status,sha256=proof['摘要值'],
                       size=entry['响应字节数'],path=entry['证据'],final_url=entry.get('最终网址',entry['网址']),
                       origin_verified=entry.get('源站已核',False)))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError):
        raise ValueError('采集尝试与范围、时间、HTTP、路径、字节或摘要不符，未登记') from None

def _collect_radar(a):
    store=_collect_path(a.store)
    out=_collect_path(a.out)
    _board_check(store.is_dir() and not out.is_relative_to(store) and not store.is_relative_to(out),
                 '请使用独立于采集库的本机预警目录')
    head=_pulse_head(store)
    _board_check(head,'没有完整采集快照')
    current,depth=_collect_open(store,head,True)
    dest,meta=current
    _board_check(meta['期数']==depth and _renewal_day(a.as_of) and a.as_of>=meta['日期'],'预警日期不应早于快照日期')
    if '政府采购.json' in meta['文件']:
        proc=read(_guard_path(dest/'政府采购.json'))
    else:
        track=read(_guard_path(dest/'采购增量.json'))
        _tracking_prior(track)
        proc=_radar_combine({},None,False,track,meta['范围'])
    _board_check(_pulse_head(store)==head,'采集快照变化，先重新核对')
    scope=_fp([str(store),meta['归属'],meta['范围'],meta['窗口']])
    result=_radar_generate(out,proc['预警输入'],a.as_of,meta['范围']['虚构示例'],scope,head,depth)
    result['政府采购未解析数']=len(proc['未解析'])
    return result
