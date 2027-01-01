"""Read-only scheduling for an explicit set of search groups. No sleeping or request replay."""


def _retryqueue_delay(item,stamp):
    """Return an absolute server deadline. Never shorten Retry-After to a local cap."""
    from datetime import timedelta
    from email.utils import parsedate_to_datetime
    values=[v for k,v in item.items() if k.lower()=='retry-after']
    if not values:return stamp
    if len(values)!=1:raise ValueError('等待时间重复')
    value=str(values[0]).strip()
    if re.fullmatch('[0-9]{1,12}',value):return stamp+timedelta(seconds=int(value))
    if not re.fullmatch(r'[A-Za-z]{3}, [0-9]{2} [A-Za-z]{3} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT',value):
        raise ValueError('等待时间格式待核')
    return parsedate_to_datetime(value)


def _retryqueue_reason(item):
    why=str(item.get('原因',''))
    codes={str(item[k]).strip() for k in ('HTTP状态','状态码','HTTP响应码') if k in item}
    if not codes:
        codes=set(re.findall(r'(?<![\d.])(?:40[138]|429|5[0-9]{2})(?![\d.])',why))
    if codes & {'401','403'} or re.search('验证码|人机验证|鉴权|未授权|登录|权限|拒绝访问|访问被拒|captcha|forbidden|unauthorized',why,re.I):
        return '权限受限',0
    if len(codes)>1:return '响应状态待核',0
    code=next(iter(codes),'')
    if code=='429' or (not code and re.search('限流|请求过多|频繁|rate.limit|too many requests',why,re.I)):
        return '限流',15
    if code=='408' or re.fullmatch('5[0-9]{2}',code) or (not code and re.search(
            '超时|连接重置|连接中断|网络中断|timeout|timed out|econnreset',why,re.I)):
        return '临时故障',5
    return '受阻原因待核',0


def _retryqueue_status(visits,now):
    """Only a real new observation counts as progress. A retry date alone is never a recovery."""
    from datetime import timedelta
    if not visits:return '可执行','首次检索',''
    last=visits[-1]
    if last['结果']=='进展':
        if len(visits)>1 and last['摘要值']==visits[-2]['摘要值'] and _efficiency_route(last)==_efficiency_route(visits[-2]):
            return '需人工','同入口连续重复证据',''
        return '可执行','续查断点',''
    if last['结果']=='无新增':
        if len(visits)>1 and visits[-2]['结果']=='无新增':return '需人工','连续无新增',''
        return '可执行','改查同范围其他公开依据',''
    reason,minutes=_retryqueue_reason(last)
    if not minutes:return '需人工',reason,''
    consecutive=[]
    for item in reversed(visits):
        if item['结果']!='受阻' or item.get('网址')!=last.get('网址'):break
        consecutive.append(item)
        if len(consecutive)>=4:return '需人工','同入口连续受阻达到上限',''
    try:
        until=None
        for n,item in enumerate(reversed(consecutive)):
            kind,wait=_retryqueue_reason(item)
            if not wait:return '需人工',kind,''
            stamp=_board_deadline(item['登记时间'].replace('Z','+00:00'))
            if stamp>now+timedelta(seconds=30):return '需人工','登记时间超前',''
            # Preserve a longer server embargo on an earlier attempt at the same endpoint.
            until=max(until or stamp,stamp+timedelta(minutes=wait*2**n),_retryqueue_delay(item,stamp))
        if until>now:return '等待',reason,until.astimezone(now.tzinfo).isoformat()
    except (ValueError,OverflowError,TypeError,KeyError,AttributeError):
        return '需人工','登记时间或 Retry-After 待核',''
    return '可执行','退避期已过，先复核来源',''


def _retryqueue_group(folder,job,visits,held,now):
    key=job['编号']
    if key in held or _held_visits(folder,job,visits):
        return '受限待核','已有受限断点','',''
    missing=job.get('未核子任务',[])
    active=[x for x in visits if x['依据号']==job['依据号']]
    if not missing:return (*_retryqueue_status(active,now),'')
    # An exhausted child must not hide eligible siblings. Do not return arbitrary column labels.
    options=[]
    for sid in job.get('可续子任务',missing):
        if not isinstance(sid,str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}',sid):continue
        child=[x for x in active if x.get('子任务号')==sid]
        state,why,when=_retryqueue_status(child,now)
        options.append((state,why,when,sid,len(child)))
    if not options:return '需人工','子任务标识待核','',''
    chosen=min(options,key=lambda x:({'可执行':0,'等待':1,'需人工':2}[x[0]],x[2],x[4],x[3]))
    return chosen[:4]


def _retryqueue_pick(folder,job,allowed,now,*,baseline=None,limit=5):
    """Return at most one next key. The caller owns authorization, gap exclusions and run identity."""
    from datetime import datetime as Instant
    check=_board_check
    check(type(limit) is int and 1<=limit<=100 and isinstance(now,Instant) and now.utcoffset() is not None,
          '轮次上限或当前时区不符')
    check(isinstance(allowed,(list,tuple,set,frozenset)) and
          all(isinstance(s,str) and re.fullmatch('S[0-9]{4}',s) and s!='S0000' for s in allowed)
          and len(set(allowed))==len(allowed),'授权检索组不合法或重复')
    folder=_evidencecare_path(folder,'dir')
    before=_efficiency_stamp(folder)
    scope=read(folder/'plan.json')
    data=read(folder/'results.json')
    check(data['范围号']==scope['范围号']==digest({k:v for k,v in scope.items() if k!='范围号'}),
          '续查批次范围变化')
    area=job.get('地区')
    tasks={t['任务号']:t['地区'] for t in scope['地区与检索组']}
    check(present(area) and area!='统筹' and len(tasks)==len(scope['地区与检索组']) and area in tasks.values()
          and all(tasks.get(s)==area for s in allowed),'授权检索组与本轮地区不符')
    # Audit current work items, but leave unrelated missing historical files to the caller's gap filter.
    report,history,held,_,marker=_efficiency_journal(folder,scope,data,audit(scope,data,folder))
    by_key={j['编号']:j for j in report['待办']}
    counts={'检索日志:'+s:len(history.get('检索日志:'+s,[])) for s in sorted(allowed)}
    if baseline is None:baseline=counts
    check(isinstance(baseline,dict) and all(isinstance(k,str) and type(n) is int and
          0<=n<=len(history.get(k,[])) for k,n in baseline.items()),'尝试次数回退或本轮基线不符')
    delta={k:n-baseline.get(k,0) for k,n in counts.items()}
    used=sum(delta.values())
    details=[]
    ready=[]
    for key,total in counts.items():
        item=by_key.get(key)
        if item is None:
            state,why,when,sid='不在待办','无可续断点','',''
        else:
            check(item['类别']=='检索日志' and item['地区']==area and item['任务号']==item['对象']==key[5:],
                  '待办编号或地区不符')
            state,why,when,sid=_retryqueue_group(folder,dict(item),history.get(key,[]),held,now)
            if state=='可执行':
                if delta[key]:state,why='本轮已查','本轮每组最多一次'
                elif used>=limit:state,why='留待下轮','本轮达到上限'
                else:ready.append((total,item['优先级'],key,sid))
        details.append(dict(编号=key,状态=state,原因=why,重试时间=when,子任务号=sid,尝试次数=total,本轮新增=delta[key]))
    check(_efficiency_stamp(folder)==before,'续查断点读取期间变化，须重新核对')
    stat=Counter(row['状态'] for row in details)
    times=[row['重试时间'] for row in details if row['状态']=='等待']
    _,_,key,sid=min(ready) if ready else (0,0,'','')
    verdict=('可续查' if key else '本轮达到上限' if used>=limit else '等待退避' if times else
             '需人工复核' if stat['需人工'] or stat['受限待核'] else '本轮无可执行检索')
    return dict(状态=verdict,下一编号=key,下一子任务号=sid,本轮已查数=used,可执行数=len(ready),
                等待数=stat['等待'],需人工数=stat['需人工']+stat['受限待核'],受限待核数=stat['受限待核'],
                最早重试时间=min(times,key=_board_deadline,default=''),明细=details,
                快照号=marker,当前次数=counts,允许直接采集=False)


def _retryqueue_selftest():
    from datetime import timedelta
    start=_board_deadline('2026-01-01T00:00:00+00:00')
    item=dict(结果='受阻',原因='HTTP 429',登记时间=start.isoformat(),网址='https://example.org')
    saved=dict(item,**{'Retry-After':'Thu, 01 Jan 2026 01:00:00 GMT'})
    check=_board_check
    check(_retryqueue_status([saved],start+timedelta(minutes=59))[0]=='等待'
          and _retryqueue_status([saved],start+timedelta(hours=1))[0]=='可执行'
          and _retryqueue_status([dict(item,原因='timeout')],start)[0]=='等待'
          and all(_retryqueue_status([dict(item,原因=s)],start)[0]=='需人工' for s in ('401','403','验证码'))
          and _retryqueue_status([item]*4,start)[0]=='需人工','检索退避演练不符')
    return dict(状态='通过',离线通过=True,演练=True,已发请求=False)
