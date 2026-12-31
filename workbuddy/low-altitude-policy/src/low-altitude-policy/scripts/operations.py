"""Unattended run limits, verified observations and local productivity history."""
def _ops_job(state,binding):
    work=[j for j in state['现状'].values() if j['状态']=='执行中' and j['执行端']==binding['成员名']]
    return work[0] if len(work)==1 else {}


def _ops_limit(con,scope,run):
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='run_limits'").fetchone():
        row=con.execute("SELECT deadline FROM run_limits WHERE scope=? AND lease=?",(scope,run)).fetchone()
        if row:return row[0]
    return None


def _ops_budget(con,scope,run,path):
    data=_auto_observation(path)
    _board_check(data.get('运行号')==run and data.get('来源')=='客户端实际截止'
                 and isinstance(data.get('截止时间'),str),'客户端时限须来自本轮实际运行记录')
    end=int(_board_deadline(data['截止时间']).timestamp())
    con.execute('CREATE TABLE IF NOT EXISTS run_limits(scope TEXT,lease TEXT,deadline INTEGER,PRIMARY KEY(scope,lease))')
    con.execute('INSERT INTO run_limits VALUES(?,?,?) ON CONFLICT(scope,lease) DO UPDATE SET deadline=min(deadline,excluded.deadline)',
                (scope,run,end))


def _ops_clock(con,scope,run,state,binding,until,now):
    job=_ops_job(state,binding)
    epoch=int(now.timestamp())
    ends={'本机窗口':until,'任务租期':int(_board_deadline(job['期限']).timestamp()) if job else None,
          '成员分段':_segment_end(con,scope,run,job['记录号']) if job else None,'客户端预算':_ops_limit(con,scope,run)}
    constraint=min((k for k,v in ends.items() if v is not None),key=ends.get)
    left=max(0,ends[constraint]-epoch)
    beat=max(0,until-epoch-900)
    advice=('保留断点并收尾' if left<=120 else '先续本机窗口并重读任务头' if beat==0 else
            '续查本轮已授权范围，按时登记断点')
    return {**{k+'余秒':max(0,v-epoch) if v is not None else None for k,v in ends.items()},
            '有效余秒':left,'最早限制':constraint,'心跳建议秒后':beat,'收尾预留秒':120,
            '窗口不足':left<=120,'操作提示':advice,'授予执行权':False}


def _ops_retry(visits,keys,now):
    """Rate hints change ordering only. Never replay a request or skip a check."""
    advice=[]
    visits={_efficiency_name(k):v for k,v in visits.items()}
    for key in keys:
        items=visits.get(key,[])
        if not items or items[-1].get('结果')!='受阻':continue
        item=items[-1]
        reason=item.get('原因','').lower()
        count=0
        for x in reversed(items):
            if x.get('结果')!='受阻' or (_efficiency_route(item),item.get('依据号'))!=(_efficiency_route(x),x.get('依据号')):break
            count+=1
        category,action,minutes='一般受阻','核对来源并换用同范围公开入口',0
        if re.search('验证码|权限|未授权|登录|401|鉴权',reason):
            category,action='权限受限','暂停该入口并核权限，禁止绕过'
        elif re.search('429|限流|请求过多|频繁',reason):
            category,action,minutes='限流','遵守服务端等待时间，先查其他组',15
        elif re.search('403|拒绝访问',reason):
            category,action='访问受阻','核实公开页面及附件入口，禁止重复直连'
        elif re.search('超时|timeout|网络|连接|50[0234]',reason):
            category,action,minutes='网络异常','先查其他组，到时复核网络后再查',5
        elif re.search('分页|末页|边界|跳转',reason):
            category,action='栏目边界','改查所属栏目、子栏和原始分页依据'
        elif re.search('文件|路径|证据|摘要',reason):
            category,action='本地证据','先运行 evidencecare inspect，核对原始摘要'
        seconds=None
        if minutes:
            start=_board_deadline(item['登记时间'])
            seconds=max(0,int((start-now).total_seconds())+60*min(60,minutes*2**min(4,count-1)))
        advice.append(dict(编号=key,类别=category,连续受阻=count,同入口建议至少等待秒=seconds,
                         下一步=action,允许自动重发=False))
    return advice


def _ops_resumed(folder,items):
    """Only a later, re-hashed observation on this exact route may signal recovery."""
    failed={}
    for x in items:
        key=(x.get('编号'),_efficiency_route(x),x.get('依据号'))
        if not x.get('网址'):continue
        if x['结果']=='受阻':
            failed[key]=x
            continue
        if x['结果']!='进展' or key not in failed:continue
        prev=failed.pop(key)
        try:
            if (_board_deadline(prev['登记时间'])>=_board_deadline(x['登记时间']) or
                prev['摘要值']==x['摘要值'] or
                any(digest({k:v for k,v in item.items() if k not in ('记录号','登记时间')})!=item['记录号']
                    for item in (prev,x))):continue
            if all(file_facts(folder,y['证据'])['摘要值']==y['摘要值'] for y in (prev,x)):yield prev['记录号'],x['记录号']
        except (TypeError,KeyError,ValueError,OSError):continue


def _ops_meter(con,scope,run,job,result,now):
    """One baseline per assignment/run. Closed runs retain counters only."""
    con.execute('''CREATE TABLE IF NOT EXISTS run_productivity(
        scope TEXT,lease TEXT,slot TEXT,started INTEGER,observed INTEGER,baseline TEXT,
        summary TEXT,closed INTEGER,PRIMARY KEY(scope,lease,slot))''')
    if result.get('已结束'):
        rows=con.execute('SELECT summary FROM run_productivity WHERE scope=? AND lease=?',(scope,run)).fetchall()
        if len(rows)==1:result['采集效率']=json.loads(rows[0][0])
        con.execute('UPDATE run_productivity SET closed=?,baseline=NULL WHERE scope=? AND lease=?',
                    (int(now.timestamp()),scope,run))
        return
    if not job or not result.get('快照号') or not result.get('批次目录'):return
    slot=_fp([scope,job['任务号'],job['轮次']])
    folder=Path(result['批次目录'])
    saved=con.execute('SELECT path FROM checkpoints WHERE slot=?',(slot,)).fetchone()
    _board_check(saved==(os.path.normcase(str(folder)),),'效率统计与已登记批次不一致')
    snap=_efficiency_snapshot(folder,job['地区'],trusted=result.get('断点状态')=='已登记')
    _board_check(snap['快照号']==result['快照号'] and snap['范围号']==result['范围号'],'统计时断点已变化')
    row=con.execute('SELECT baseline FROM run_productivity WHERE scope=? AND lease=? AND slot=?',(scope,run,slot)).fetchone()
    before=json.loads(row[0]) if row else None
    diff=_efficiency_diff(before,snap)
    metrics={k:v for k,v in diff.items() if type(v) in (int,bool) or v is None}
    metrics.update(任务号=job['任务号'],统计范围='本轮首次至末次已核断点',本次快照=snap['快照号'][:10],
                   可执行数=snap['可执行数'],受限待核数=snap['受限待核数'],已留尝试数=snap['已留尝试数'])
    advice=_efficiency_advice(snap)
    result.update(采集效率=metrics,采集建议=advice)
    epoch=int(now.timestamp())
    con.execute('UPDATE run_productivity SET baseline=NULL WHERE scope=? AND lease<>? AND baseline IS NOT NULL',(scope,run))
    con.execute('''INSERT INTO run_productivity VALUES(?,?,?,?,?,?,?,NULL)
        ON CONFLICT(scope,lease,slot) DO UPDATE SET observed=excluded.observed,summary=excluded.summary''',
        (scope,run,slot,epoch,epoch,json.dumps(snap,ensure_ascii=False) if not row else None,json.dumps(metrics,ensure_ascii=False)))
    visits=read(_guard_path(folder/'续查'/'任务进度.json'))
    _board_check(visits['快照号']==snap['快照号'],'建议生成时断点已变化')
    keys=advice['建议顺序']
    blocked=_ops_retry(visits['尝试记录'],keys,now)
    later={r['编号'] for r in blocked if r['同入口建议至少等待秒'] or r['类别']=='权限受限'}
    result.update(异常补偿=blocked,建议先查=sorted(keys,key=lambda k:k in later))


def _ops_enrich(a,binding,state,con,result):
    import sqlite3
    run=result.get('运行号') or a.run
    if not run or a.action not in ('tick','resume','heartbeat','checkpoint','finish'):return
    scope=_auto_scope(binding)
    now=_board_time()
    if a.action!='finish':
        row=con.execute('SELECT until_at FROM runs WHERE scope=? AND lease=?',(scope,run)).fetchone()
        if not row:return
        clock=_ops_clock(con,scope,run,state,binding,row[0],now)
        if (a.action in ('checkpoint','resume') and clock['心跳建议秒后']==0 and not clock['窗口不足']
                and result.get('快照号') and result.get('断点状态') in ('已登记','复用原批次')):
            until=int(now.timestamp())+1500
            con.execute('UPDATE runs SET until_at=? WHERE scope=? AND lease=?',(until,scope,run))
            clock=_ops_clock(con,scope,run,state,binding,until,now)
            clock['已自动续本机窗口']=True
        result['窗口核对']=clock
        if clock['窗口不足']:
            if result.get('允许开工'):result.update(允许开工=False,状态='有效窗口不足，先收尾')
            con.execute('DELETE FROM grants WHERE scope=? AND lease=?',(scope,run))
    try:
        _ops_meter(con,scope,run,_ops_job(state,binding),result,now)
    except (ValueError,TypeError,OSError,KeyError,AttributeError,OverflowError,RecursionError,sqlite3.Error):
        result['统计提醒']='效率或补偿建议未核实，沿用原断点，禁止推定进展或修改检索范围'
