"""One signed, non-renewable 24-hour pilot on the existing client plan. No scheduler or network."""


def _pilot_schedule(path,binding):
    """A launch may already be underway, so a future next-run value is not proof of identity."""
    data=_auto_observation(path)
    check=_board_check
    target=_schedule_result(argparse.Namespace(action='plan',cadence='hourly'),binding)['计划'][0]
    data,_=_clientmap_schedule(data,Path(binding['工作空间']),_board_time())
    jobs=data.get('任务')
    check(data.get('清单完整') is True and isinstance(jobs,list) and len(jobs)<=10000 and
          all(isinstance(j,dict) and isinstance(j.get('提示词'),str) and present(j.get('名称'))
              and _clientmap_token(j.get('任务标识')) for j in jobs) and
          len({j['任务标识'] for j in jobs})==len(jobs),'试点须完整读取原计划，含停用项')
    name=target['名称']
    found=[j for j in jobs if j['名称'].startswith(name) or name in j['提示词'] or
           (j.get('工作空间')==binding['工作空间'] and 'batch.py auto tick' in j['提示词'])]
    check(len(found)==1 and type(found[0].get('启用')) is bool and all(
          type(found[0].get(k)) is type(v) and found[0][k]==v for k,v in target.items() if k!='启用'),
          '原小时计划缺失、重名或内容变化，请保留原计划')
    job=found[0]
    check('分钟锚点' not in job,'原整小时单计划不应改为错峰计划')
    return job['任务标识'],job['启用']


def _pilot_lock(m):
    pin=m.get('试点')
    _board_check(isinstance(pin,dict) and set(pin)=={'计划摘要','原启用','Token阈值','到期恢复暂停'} and
                 re.fullmatch('[a-f0-9]{64}',pin.get('计划摘要','')) and type(pin['原启用']) is bool and
                 type(pin['到期恢复暂停']) is bool and not (pin['原启用'] and pin['到期恢复暂停']) and
                 type(pin['Token阈值']) is int and 0<=pin['Token阈值']<=10**10 and
                 m['格式']=='cycle-2' and m['小时']==24 and m['新件上限']>0,
                 '须使用已锁定计划的 24 小时新件试点')
    return pin


def _pilot_is(order):
    return bool(order and order.get('结果')=='连续采集' and json.loads(order['数据'])['对象'].startswith('C3-'))


def _pilot_period(order):
    from datetime import timedelta
    start=_board_deadline(order['时间'])
    return start,start+timedelta(hours=24)


def _pilot_credit(history,usage,plan,start,now,threshold,active):
    # The current in-flight session is not billed yet. Never derive actual token counts from characters.
    if not threshold:return '未设置'
    try:
        rows=history['运行记录']
        lo,hi=(_board_deadline(history[k]) for k in ('统计开始','统计结束'))
        if not (lo<=start and history.get('清单完整') is True and history.get('总条数')==len(rows)
                and (history.get('hasMore') is False or history.get('分页完整') is True)
                and history.get('hasMore') is not True and history.get('分页完整') is not False
                and _board_deadline(active['开始时间'])<=hi<=_board_deadline(history['读取时间'])<=now
                and all(lo<=_board_deadline(r['开始时间'])<=hi for r in rows)):return '用量待核'
        prev=[r for r in rows if r.get('运行标识')!=active['运行标识']
              and start<=_board_deadline(r['开始时间'])<=hi]
        if not prev:return '首次运行'
        if any(not r.get('结束时间') or r.get('状态') not in ('成功','失败','取消') for r in prev):
            return '用量待核'
        window=dict(history,运行记录=prev,总条数=len(prev))
        t=_dayruns_measure(window,usage,plan,start,now,now)['Token']
        if t['覆盖运行数']!=len(prev) or type(t['总量']) is not int:return '用量待核'
        return '达到用量阈值' if t['总量']>=threshold else '上期用量已核'
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return '用量待核'


def _pilot_event(a,binding,pin,order,now):
    plan,enabled=_pilot_schedule(a.schedule,binding)
    check=_board_check
    check(enabled and _fp(plan)==pin['计划摘要'],'原小时计划未启用或标识变化')
    check(a.history,'缺少原计划本轮真实运行记录')
    raw,_=_clientmap_read(a.history)
    history,_=_clientmap_history(raw,[plan],now)
    active=[r for r in history['运行记录'] if r['状态']=='执行中']
    check(len(active)==1 and active[0]['触发来源'] in ('定时','补跑') and not active[0].get('errorCode')
          and not active[0].get('结束时间'),'须有唯一正在执行的原计划定时或补跑记录')
    event=active[0]
    start,end=_pilot_period(order)
    stamp=_board_deadline(event['开始时间'])
    check(start<=stamp<=now and (now-stamp).total_seconds()<1500,'试点启动记录过旧或早于签发')
    slot=int((stamp-start).total_seconds()//3600)
    check(_board_deadline(history['读取时间'])<=now,'运行回读时间晚于当前时点')
    try:
        usage=_auto_observation(a.usage) if pin['Token阈值'] and getattr(a,'usage',None) else None
        hint=_pilot_credit(raw if '运行记录' in raw else history,usage,plan,start,now,pin['Token阈值'],event)
    except (OSError,ValueError,TypeError,KeyError,RecursionError,OverflowError):
        hint='用量待核'
    known={(_fp([plan,r['运行标识']]),int((_board_deadline(r['开始时间'])-start).total_seconds()//3600),
            r['触发来源']) for r in history['运行记录']}
    return slot,_fp([plan,event['运行标识']]),event['触发来源'],hint,known


def _pilot_ready(con):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot_visits'").fetchone())


def _pilot_quiet(binding):
    root,_=_collab_home(readonly=True)
    def busy(db):
        return db.execute('SELECT 1 FROM runs WHERE scope=? AND until_at>?',
                          (_auto_scope(binding),int(_board_time().timestamp()))).fetchone()
    _board_check(not _checkup_db(root,'automation.sqlite3',busy),'旧窗口尚未结束，禁止签发试点')


def _pilot_admit(a,con,binding,state,run,now):
    """Called while holding the sole local writer transaction, before opening a lease."""
    job=_ops_job(state,binding)
    order=_order_current(state,job)
    if not _pilot_is(order):
        if getattr(a,'pilot',False):return dict(状态='未见本人当前试点，禁止转为普通采集',跳过试点=True)
        return {}
    if not getattr(a,'pilot',False):
        return dict(状态='本指令须按试点流程提供原计划与实际运行记录',跳过试点=True)
    folder=_intake_folder(con,binding,job)
    m=_intake_list(folder,binding,job,order)
    pin=_pilot_lock(m)
    slot,key,kind,hint,known=_pilot_event(a,binding,pin,order,now)
    scope=_auto_scope(binding)
    approval=order['记录号']
    con.execute("""CREATE TABLE IF NOT EXISTS pilot_visits(
        approval TEXT,slot INTEGER,event TEXT UNIQUE,lease TEXT UNIQUE,origin TEXT,
        hint TEXT,mode TEXT,PRIMARY KEY(approval,slot)) WITHOUT ROWID""")
    last=con.execute('SELECT max(slot) FROM pilot_visits WHERE approval=?',(approval,)).fetchone()[0]
    if con.execute('SELECT 1 FROM pilot_visits WHERE event=?',(key,)).fetchone() or (last is not None and slot<=last):
        return dict(状态='该触发或小时已核，禁止重复开轮',跳过试点=True)
    # Expiration and cost limits cannot cancel the proof chain on a send already initiated.
    if pin['Token阈值']:
        prior=set(con.execute('SELECT event,slot,origin FROM pilot_visits WHERE approval=?',(approval,)))
        if not prior<=known:hint='用量待核'
    due=now>=_pilot_period(order)[1]
    block=due or hint in ('用量待核','达到用量阈值')
    if block:
        noted=set(_cycle_noted(folder,m,state,binding))
        unsettled=noted and noted.intersection(_solo_limit(binding,state,job,folder,order)['待逐件核对'])
        if not (unsettled or writer_pending(binding) or _auto_pending(con,scope) or
                con.execute('SELECT 1 FROM issue_outbox WHERE scope=?',(scope,)).fetchone()):
            return dict(状态='试点已到期' if due else hint,跳过试点=True,指令已到期=due,
                        原计划原为停用=not pin['原启用'],用量判断=hint,
                        建议恢复原暂停=due and pin['到期恢复暂停'],计划摘要前缀=pin['计划摘要'][:12])
    mode='仅对账' if block else '按指令'
    con.execute('INSERT INTO pilot_visits VALUES(?,?,?,?,?,?,?)',(approval,slot,key,run,kind,hint,mode))
    return dict(试点启动=dict(触发来源=kind,第几小时=slot+1 if slot<24 else None,模式=mode,用量判断=hint))


def _pilot_restricted(con,order,run):
    def read_visit(db):
        if not _pilot_ready(db):return None
        return db.execute('SELECT mode FROM pilot_visits WHERE approval=? AND lease=?',
                          (order['记录号'],run)).fetchone()
    if con is None:
        root,_=_collab_home(readonly=True)
        result=_checkup_db(root,'automation.sqlite3',read_visit)
    else:result=read_visit(con)
    _board_check(result and result[0] in ('仅对账','按指令'),'该窗口未经原计划试点确认')
    return result[0]=='仅对账'


def _pilot_count(order,scope):
    root,_=_collab_home(readonly=True)
    def fetch(con):
        if not _pilot_ready(con):return []
        return list(con.execute("""SELECT v.slot,v.origin,v.mode,f.closed_at,f.reason
           FROM pilot_visits v LEFT JOIN finished_runs f ON f.lease=v.lease AND f.scope=?
           WHERE v.approval=? ORDER BY v.slot""",(scope,order['记录号'])))
    slots=_checkup_db(root,'automation.sqlite3',fetch)
    rows=[r for r in slots if 0<=r[0]<24]
    return dict(进入本机窗口=len(rows),已结束窗口=sum(bool(r[3]) for r in rows),
                未见结束回执=sum(not r[3] for r in rows),补跑进入=sum(r[1]=='补跑' for r in rows),
                仅对账=sum(r[2]=='仅对账' for r in rows),期后对账窗口=len(slots)-len(rows),
                进入小时=[r[0]+1 for r in rows])


def _pilot_cost(runs,quality,whole):
    meter=runs['Token']
    available=(whole and runs['历史范围完整'] and not runs['终态未核数'] and
               meter['覆盖运行数']==runs['已观测触发数'] and meter['总量'] is not None)
    def unit(k):
        n=quality[k]['分子']
        return round(meter['总量']/n,2) if available and n else None
    return dict(整窗用量已核=available,每件真实入库Token=unit('新件真实入库率'),
                每次有效采集Token=unit('有效采集率'),口径='整窗计划实测总用量除以对应产出，含失败及补跑开销')


def _pilot_save(out,folder,report):
    out=_evidencecare_path(out,'new')
    root,_=_collab_home(readonly=True)
    _board_check(not any(out.resolve().is_relative_to(x.resolve()) for x in (folder,root,REF.parent)),
                 '日报请存入批次与协作状态目录外的全新私有目录')
    def val(n):return '待核' if n is None else str(n)
    r=report['运行']
    t=r['Token']
    quality=report['成效']
    cost=report['单位用量']
    lines=['# '+report['范围'],'',report['起点']+' 至 '+report['截止']+'（不含截止时刻）',
           '','复核于 '+report['核对时点']+'。'+report['进度']+'。历史核对结果为'+r['历史状态']+'。',
           '','## 入库与采集','','|指标|分子|分母|比率|','|---|---:|---:|---:|']
    for key in ('新件真实入库率','有效采集率','重复异常率'):
        row=quality[key]
        rate='—' if row['比率'] is None else format(row['比率'],'.2%')
        lines.append('|%s|%s|%s|%s|'%(key,row['分子'],row['分母'],rate))
    lines.extend(['','分母为零时不计算比率。具体排除原因与证据缺口见同目录 JSON。','',
                  '## 原计划运行','','|项目|结果|','|---|---:|'])
    for k in ('已结束小时数','可判定小时数','定时触发覆盖小时数','定时成功覆盖小时数','未核小时数',
              '定时次数','定时成功次数','定时失败次数','限流失败数','补跑次数','手动次数','终态未核数'):
        lines.append('|%s|%s|'%(k,val(r[k])))
    if report['本机']:
        local=report['本机']
        lines+=['','本机进入窗口 %d 次，已结束 %d 次，仅对账 %d 次。'%(local['进入本机窗口'],local['已结束窗口'],local['仅对账']),
                '','进入的小时序号为 '+('、'.join(map(str,local['进入小时'])) or '无')+'。']
    lines+=['','## Token 消耗','',t['状态']+'，已核 '+str(t['覆盖运行数'])+' 次，总量 '+val(t['总量'])+'。',
            '','每件真实入库 '+val(cost['每件真实入库Token'])+'，每次有效采集 '+val(cost['每次有效采集Token'])+'。',
            '','仅在完整试点结束并取得全部用量时计算单位用量。','','## 后续处理','']
    lines+=['- '+item for item in report['建议']+quality['质量提示']]
    lines+=['','本报告只用于复核，不会变更计划、发令、续期或验收。']
    out.mkdir(mode=0o700)
    write(out/'试点复盘.json',report)
    with (out/'试点复盘.md').open('x',encoding='utf-8') as f:f.write('\n'.join(lines)+'\n')


def _pilot_report(a,folder,binding,job,order,m,view,rows,base):
    from datetime import timedelta
    check=_board_check
    plan,enabled=_pilot_schedule(a.schedule,binding)
    is_trial=_pilot_is(order)
    if is_trial:
        pin=_pilot_lock(m)
        check(_fp(plan)==pin['计划摘要'],'计划标识变化，不得拼接试点运行历史')
    start=_board_deadline(order['时间'])
    deadline=start+timedelta(hours=m['小时'])
    now=_board_time()
    check(start<=now and m['小时']<=24,'本报告只支持已签发且不超过 24 小时的当前指令')
    def source(p):
        if not p:return None
        src=_evidencecare_path(p)
        check(src.stat().st_size<=4194304,'运行或用量文件过大')
        return read(src)
    done=now>=deadline
    history,usage=source(a.history),source(a.usage)
    stats=_dayruns_measure(history,usage,plan,start,deadline,now)
    quality=_daymetrics_measure(folder,job,order,m,{**base,**view},rows,start,deadline)
    local=_pilot_count(order,_auto_scope(binding)) if is_trial else None
    advice=[]
    if not is_trial:advice.append('旧指令未锁定客户端计划，记录仅作同窗对照，不据此判断试点运行。')
    if not stats['历史范围完整']:advice.append('在试点结束后按原计划完整导出跨日运行记录，保留未核时段。')
    if stats['限流失败数']:advice.append('有客户端限流，保留原小时计划，不叠加触发。')
    if local and local['未见结束回执']:advice.append('核对中断窗口的原上传票据与待回读记录，禁止重发。')
    if not stats['Token']['覆盖运行数']:advice.append('未见可核用量，只比较摘要长度，不估报 Token 节省比例。')
    if quality['重复异常率']['分子']:advice.append('优先处理重复异常的同一根因，保留原始异常明细。')
    if not advice:advice.append('结合授权范围查看实物增长与证据缺口，整批仍须独立验收。')
    period_ok=bool(done and is_trial and local['进入本机窗口']<= (stats['已观测触发数'] or 0))
    if period_ok and local['进入本机窗口']:
        # The existence of 24 rows does not prove the locally admitted launches were among them.
        period_ok=stats['历史范围完整']
        if period_ok:
            from collections import Counter
            hits,_,_=_dayruns_history(history,plan,start,deadline,now,Counter())
            seen={(_fp([plan,key]),int((stamp-start).total_seconds()//3600),item['触发来源'])
                  for key,(stamp,_,item,_) in hits.items()}
            root,_=_collab_home(readonly=True)
            def prior(db):
                return set(db.execute('SELECT event,slot,origin FROM pilot_visits WHERE approval=? AND slot<24',
                                      (order['记录号'],)))
            period_ok=_checkup_db(root,'automation.sqlite3',prior)<=seen
    if is_trial and done and not period_ok:advice.append('本机触发与客户端历史尚未完全对应，暂不计算单位用量。')
    report=dict(范围='24 小时原计划试点' if is_trial else '历史指令观察',试点已签发=is_trial,
                进度='指令已到期' if done else '中途复核',起点=start.isoformat(),截止=deadline.isoformat(),
                核对时点=now.isoformat(),原计划启用=enabled,指令号前缀=order['记录号'][:10],
                原计划原为停用=not pin['原启用'] if is_trial else None,
                已授权到期恢复暂停=pin['到期恢复暂停'] if is_trial else False,
                运行=stats,成效=quality,本机=local,单位用量=_pilot_cost(stats,quality,period_ok),建议=advice,
                允许自动续签=False,定时计划已更改=False)
    if a.out:_pilot_save(a.out,folder,report)
    return {**base,**report}


def _pilot_selftest():
    from datetime import timedelta
    _daymetrics_selftest()
    start=_board_deadline('2030-01-01T09:25:00+08:00')
    end=start+timedelta(hours=24)
    events=[]
    for n in range(24):
        ts=start+timedelta(minutes=60*n+15)
        row=dict(任务标识='demo-hourly',运行标识='demo-'+str(n),开始时间=ts.isoformat(),
                 结束时间=(ts+timedelta(seconds=30)).isoformat(),触发来源='补跑' if n==3 else '定时',
                 状态='失败' if n==5 else '成功')
        if n==5:row['errorCode']='automation-rate-limited'
        events.append(row)
    h=dict(运行记录=events+[events[0]],读取时间=end.isoformat(),统计开始=start.isoformat(),
           统计结束=end.isoformat(),清单完整=True,总条数=24,hasMore=False)
    d=_dayruns_measure(h,None,'demo-hourly',start,end,end)
    _board_check(d['历史范围完整'] and d['可判定小时数']==24 and d['定时次数']==23 and
                 d['定时成功覆盖小时数']==22 and d['补跑次数']==d['限流失败数']==1 and
                 d['Token']['总量'] is None and d['重复记录数']==1,'试点核算自检失败')
    return dict(离线通过=True,虚构演练=True,可判定小时数=24,定时成功覆盖小时数=22,补跑次数=1,限流失败数=1,
                Token=None,总表已更改=False,定时计划已更改=False)
