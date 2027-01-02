"""A bounded owner instruction. WorkBuddy alone performs network and remote writes."""


def _cycle_parser(sub):
    cmds=sub.add_parser('cycle',help='按负责人核定范围跨轮续查、按序消化已核主件').add_subparsers(dest='action',required=True)
    for action in ('preview','stage','next','report','take','record','release','lookup','export','day','daytest','selftest','newtest','closure','citytest','scout','qualify','screen','filingtest'):
        p=cmds.add_parser(action,allow_abbrev=False)
        if action in ('selftest','newtest','daytest','citytest','filingtest'):continue
        for name in ('workspace','sheet','facts','folder','snapshot'):
            p.add_argument('--'+name,type=Path,required=True)
        for name in ('task','head'):p.add_argument('--'+name,required=True)
        if action in ('preview','stage'):
            p.add_argument('--pilot-schedule',type=Path)
            p.add_argument('--restore-paused',action='store_true')
            p.add_argument('--token-budget',type=int,default=0)
            p.add_argument('--new-limit',type=int,default=0)
            p.add_argument('--source-host',action='append',default=[])
            p.add_argument('--version',action='append',default=[])
            g=p.add_mutually_exclusive_group()
            g.add_argument('--group',action='append',default=[])
            g.add_argument('--all-groups',action='store_true')
            for flag,n in [('per-run',3),('backlog',20),('hours',24),('search-limit',3),('max-attempts',20)]:
                p.add_argument('--'+flag,type=int,default=n)
        if action=='stage':
            p.add_argument('--out',type=Path,required=True)
            p.add_argument('--human',action='store_true',required=True)
            p.add_argument('--expect',required=True)
        if action in ('next','take','record','release','lookup','scout','qualify'):
            p.add_argument('--run',required=True)
        if action=='next':p.add_argument('--plan',action='store_true')
        if action=='record':
            p.add_argument('--record',required=True)
            p.add_argument('--discovery')
        if action=='screen':
            p.add_argument('--entry',required=True)
            p.add_argument('--input',type=Path)
            p.add_argument('--sha256')
            p.add_argument('--handoff',type=Path)
        if action=='scout':
            p.add_argument('--entry',required=True)
            p.add_argument('--live',action='store_true',required=True)
            p.add_argument('--allow-gateway',action='store_true')
            p.add_argument('--handoff',type=Path)
            p.add_argument('--target-key')
            p.add_argument('--allow-public-file',action='store_true')
            p.add_argument('--supplement-only',action='store_true')
            for k in ('node','core','chromium'):p.add_argument('--'+k,type=Path)
        if action=='qualify':
            p.add_argument('--pdftotext',type=Path,required=True)
            p.add_argument('--confirm-public',action='store_true')
            p.add_argument('--expect')
        if action=='lookup':
            p.add_argument('--candidate',required=True)
            p.add_argument('--fetch-pdf',action='store_true')
            p.add_argument('--detail')
            p.add_argument('--detail-sha256')
        if action=='day':
            for key in ('history','schedule','usage','out'):p.add_argument('--'+key,type=Path,required=key=='schedule')
        if action=='export':
            p.add_argument('--out',type=Path,required=True)
            p.add_argument('--history',action='store_true')


def _cycle_id(m):
    prefix='C2-'+str(m['新件上限']) if m['格式']=='cycle-2' else 'C1'
    if '试点' in m:prefix='C3-'+str(m['新件上限'])
    return prefix+'-%d-%d-%d'%(len(m['清单']),len(m['检索组']),m['小时'])


def _cycle_validate(m,ids):
    check=_board_check
    check(m['格式'] in ('cycle-1','cycle-2') and ids==_cycle_id(m),'连续指令字段不符')
    if m['格式']=='cycle-2':
        if '试点' in m:_pilot_lock(m)
        limits=_newdoc_policy(m['新件上限'],m['来源主机'])
        check(m['新件上限'] and m['检索组'] and m['来源主机']==limits['来源主机'],'新件归档必须限定来源与检索组')
    else:check(not {'新件上限','来源主机','试点'} & m.keys(),'旧指令不可扩大归档范围')
    for key,lo,hi in [('小时',1,168),('单轮归档',1,20),('单轮检索',1,20),('总尝试',1,500),('积压上限',0,100)]:
        check(type(m[key]) is int and lo<=m[key]<=hi,f'{key}应为 {lo} 至 {hi} 的整数')
    group=m['检索组']
    check(isinstance(group,list) and len(set(group))==len(group)<=100 and
          all(re.fullmatch(r'S[0-9]{4}',v) and v!='S0000' for v in group) and
          set(m['起始次数'])=={'检索日志:'+s for s in group} and
          all(type(n) is int and n>=0 for n in m['起始次数'].values()),'检索组或起始次数异常')
    pins=m['清单']
    check(len(pins)<=m['积压上限'] and all(len({p[k] for p in pins})==len(pins)
          for k in ('版本号','摘要值','政策键')),'积压清单重复或超过限额')


def _cycle_open(order,m,now):
    from datetime import timedelta
    start=_board_deadline(order['时间'])
    end=start+timedelta(hours=m['小时'])
    return start<=now<end,end.isoformat()


def _cycle_predecessor(folder,binding,job,state):
    old=_order_current(state,job)
    if old and old['结果'] in ('连续采集','批量归档'):
        flags=_solo_limit(binding,state,job,folder,old)
        if flags['待逐件核对']:
            # Expired unsent items have no transferable authorization. Re-screen them on a new approval.
            if old['结果']!='连续采集':return '上批尚未核清，请先复验原清单或由负责人另行处置'
            prev=_intake_list(folder,binding,job,old)
            if set(_cycle_noted(folder,prev,state,binding)) & set(flags['待逐件核对']):
                return '原指令有待对账或待复验件，先核实原票'
        if old['结果']=='连续采集':
            prev=_intake_list(folder,binding,job,old)
            if _cycle_open(old,prev,_board_time())[0]:
                return '有效期内已有连续指令，禁止叠加或重置限额'
    return ''


def _cycle_approve(folder,binding,job,state,m,order):
    _board_check(m['前指令']==order['上一记录'] and not _cycle_predecessor(folder,binding,job,state),'上批未核清或已有连续指令')
    _board_check((m['清单'] or m['检索组']) and _cycle_open(order,m,_board_time())[0],'清单为空或已过期')
    _board_check(not set(m['起始次数']).intersection(x['编号'] for x in _solo_attempts(folder)),'待查组新增历史缺证')
    if m['检索组']:
        check=_retryqueue_pick(folder,job,m['检索组'],_board_time())
        _board_check(check['快照号']==m['起始快照'] and check['当前次数']==m['起始次数'],'授权前断点已变化')


def _cycle_stage(a,binding,job,folder,rows,state,base,remote,gaps,scan):
    check=_board_check
    versions=a.version
    check(len(set(versions))==len(versions)<=a.backlog and all(
        re.fullmatch(r'V[0-9]{3}',v) and v!='V000' for v in versions),'指定版本重复、无效或超出积压上限')
    if versions:
        scan=[x for x in scan if x['版本号'] in versions]
        check(len(scan)==len(versions),'版本不存在或无法唯一定位')
    summary,eligible=_intake_screen(folder,binding,scan,remote)
    if versions:eligible.sort(key=lambda p:versions.index(p['版本号']))
    chosen=eligible[:a.backlog]
    requested=a.group
    if a.all_groups:
        requested=[t['任务号'] for t in read(_guard_path(folder/'plan.json'))['地区与检索组'] if t['地区']==job['地区']]
    blocked={g['编号'] for g in gaps}
    allowed=[];skipped=[];counts={};marker=''
    if requested:
        route=_retryqueue_pick(folder,job,requested,_board_time())
        marker=route['快照号']
        for item in route['明细']:
            key=item['编号']
            if key in blocked or item['状态'] not in ('可执行','等待'):
                skipped.append(dict(编号=key,原因='历史缺证' if key in blocked else item['状态']))
            else:
                allowed.append(key[5:])
                counts[key]=route['当前次数'][key]
    m=dict(格式='cycle-1',归属=_intake_binding(binding,job),任务头=a.head,范围号=_evidencecare_scope(folder),
           清单=chosen,隔离=_intake_issues(summary),实物数=base['实物数'],索引数=base['索引数'],
           复用=[x['版本号'] for x in summary if x['状态']=='复用'],跳过数=sum(x['状态']=='跳过' for x in summary),
           超限数=len(eligible)-len(chosen),积压上限=a.backlog,单轮归档=a.per_run,检索组=allowed,
           单轮检索=a.search_limit,总尝试=a.max_attempts,小时=a.hours,起始次数=counts,起始快照=marker,
           排除组=skipped,前指令=state.get('指令',{}).get(job['任务号'],{}).get('记录号',''))
    policy=_newdoc_policy(a.new_limit,a.source_host)
    if a.new_limit:
        check(allowed,'新件归档至少须有一个可批准的检索组')
        m.update(格式='cycle-2',**policy)
    check(a.pilot_schedule or not (a.token_budget or a.restore_paused),'用量阈值和恢复暂停选项仅适用于24小时试点')
    if a.pilot_schedule:
        if a.action=='stage':_pilot_quiet(binding)
        plan,enabled=_pilot_schedule(a.pilot_schedule,binding)
        m['试点']=dict(计划摘要=_fp(plan),原启用=enabled,Token阈值=a.token_budget,到期恢复暂停=a.restore_paused)
        _pilot_lock(m)
    ids=_cycle_id(m)
    _cycle_validate(m,ids)
    seal=_fp(m)
    stop=('先核清原传输或未登记文件' if remote['未决'] or remote['未登记'] else
          _cycle_predecessor(folder,binding,job,state))
    if not chosen and not allowed:stop=stop or '无合格新主件或可授权检索组'
    result=dict(**base,状态=stop or '仅预览，尚未授权',可签发=not stop,清单号=seal,差量行数=0,
                建议版本=[p['版本号'] for p in chosen],建议检索组=allowed,排除组=skipped,明细=summary,
                单轮归档=a.per_run,单轮检索=a.search_limit,总尝试=a.max_attempts,小时=a.hours,
                超限留待下批=m['超限数'])
    result.update(**policy,允许自动扩围=False)
    if '试点' in m:result.update(小时试点=True,原计划启用=enabled,到期恢复暂停=a.restore_paused,计划摘要前缀=m['试点']['计划摘要'][:12],Token阈值=a.token_budget)
    if a.action=='preview' or stop:return result
    check(a.expect==seal,'预览清单、范围或限额已变化')
    check(not a.out.resolve().is_relative_to(folder),'管理差量请存入原批次外私有目录')
    _solo_file(folder,'logs/intake-'+seal+'.json',m)
    a.mode='连续采集'
    a.table_id=binding['表标识']
    a.issue=''
    a.object=ids+'@'+seal
    return {**result,**_order_stage(a,rows,state,job)}


def _cycle_noted(folder,m,state,binding=None):
    return [p['版本号'] for p in m['清单'] if _intake_record(p,state) or
            _unresolved_locator(folder,p['摘要值'],binding)]


def _cycle_load(con,order,run,initial=None):
    """One baseline per execution lease. Never roll it forward on resume, renewal or retry."""
    if initial is not None:
        con.execute('CREATE TABLE IF NOT EXISTS cycle_start(approval TEXT,run TEXT,base TEXT,PRIMARY KEY(approval,run))')
        con.execute('INSERT OR IGNORE INTO cycle_start VALUES (?,?,?)',
                    (order['记录号'],run,json.dumps(initial,sort_keys=True)))
    row=con.execute('SELECT base FROM cycle_start WHERE approval=? AND run=?',(order['记录号'],run)).fetchone()
    _board_check(row,'本轮尚未取得连续指令基线，须先核对执行窗口')
    return json.loads(row[0])


def _cycle_window(con,binding,job,folder,order,run,flags,state,begin=False):
    m=_intake_list(folder,binding,job,order)
    restrict=_pilot_restricted(con,order,run) if run and '试点' in m else False
    now=_board_time()
    valid,until=_cycle_open(order,m,now)
    prior=set(_cycle_noted(folder,m,state,binding))
    if m['检索组']:
        blocked={d['编号'] for d in flags.get('历史缺证',[])}
        use=[s for s in m['检索组'] if '检索日志:'+s not in blocked]
        # Keep excluded groups in the counters. A missing proof cannot reset a spent budget.
        book=read(_guard_path(folder/'续查'/'任务进度.json'))['尝试记录']
        counts={k:len(book.get(k,[])) for k in m['起始次数']}
    else:counts={};use=[]
    start=dict(已发=sorted(prior),次数=counts)
    if run:
        if con is None:
            root,_=_collab_home(readonly=True)
            start=_checkup_db(root,'automation.sqlite3',lambda db:_cycle_load(db,order,run))
        else:start=_cycle_load(con,order,run,start if begin else None)
    _board_check(set(start['已发'])<=prior and set(counts)==set(start['次数']) and
                 all(m['起始次数'][k]<=start['次数'][k]<=counts[k] for k in counts),'原票、任务或尝试基线回退')
    sent=len(prior-set(start['已发']))
    used=sum(counts.values())-sum(start['次数'].values())
    total=sum(counts.values())-sum(m['起始次数'].values())
    budget=min(m['总尝试']-total,m['单轮检索']-used)
    search=dict(下一编号='',下一子任务号='',等待数=0,需人工数=0,最早重试时间='',明细=[])
    if use and valid and budget>0 and not restrict:
        query=_retryqueue_pick(folder,job,use,now,baseline=start['次数'],limit=m['单轮检索'])
        _board_check(all(counts[k]==n for k,n in query['当前次数'].items()),'读取期间尝试变化')
        search=query
    pending=set(flags['待逐件核对'])
    recover=bool(prior & pending)
    can_upload=bool(valid and sent<m['单轮归档'] and pending-prior)
    can_search=bool(search['下一编号'])
    margin=(_board_deadline(until)-now).total_seconds()
    if margin<=120 or restrict:can_upload=can_search=False
    why=('核对原票或待复验' if recover else '核对授权范围内待办' if can_upload or can_search else
         '指令已到期，等待负责人复核' if not valid else '保留指令收尾时间' if margin<=120 else '本轮达到限额' if pending or used>=m['单轮检索'] else
         '等待退避' if search['等待数'] else '检索总次数已达上限' if total>=m['总尝试'] else
         '本轮无可执行项，保持原范围')
    if restrict and not recover:why='仅限对账，本轮无未结原票'
    return dict(状态=why,待核原票=recover,指令余秒=int(margin),新件上限=m.get('新件上限',0),新件已用=len(m.get('新件',[])),
                来源主机=m.get('来源主机',[]),有本轮动作=recover or can_upload or can_search,指令截止=until,有效期内=valid,
                允许新增归档候选=can_upload,本轮已发=sent,单轮归档=m['单轮归档'],本轮已查=used,
                累计已查=total,总尝试=m['总尝试'],单轮检索=m['单轮检索'],检索调度=search,
                新增缺证排除组=sorted(set(m['检索组'])-set(use)),仅限核准清单=True)


def _cycle_gate(folder,binding,job,order,state,a,view,signed):
    if view['状态'] in ('待复验','核对原票'):return
    flags=_solo_limit(binding,state,job,folder,order)
    win=_cycle_window(None,binding,job,folder,order,a.run,flags,state)
    _board_check(win['允许新增归档候选'],'指令已过期或本轮归档已达上限')
    _board_check(not _cycle_prefer_search(win),'请先处理本轮到期检索组')


def _cycle_prefer_search(win):
    return bool(win['检索调度']['下一编号'] and (not win['允许新增归档候选'] or win['本轮已发']>win['本轮已查']))


def _cycle_dispatch(view,win,left):
    view.update(本轮调度=win,动作='收尾',下一编号='',下一子任务号='')
    if left is not None:view['有效余秒']=left
    if view['状态']=='暂停对账':
        view.update(动作='暂停对账',下一件='')
    elif view['状态'] in ('待复验','核对原票'):
        view['动作']=view['状态']
    elif (left is not None and left<=120) or (win.get('有效期内',True) and win.get('指令余秒',121)<=120):
        view.update(状态='保留收尾时间',下一件='')
    elif _cycle_prefer_search(win):
        q=win['检索调度']
        view.update(动作='采集',状态='待取得栏目许可',下一件='',下一编号=q['下一编号'],下一子任务号=q['下一子任务号'])
    elif win['允许新增归档候选'] and view['下一件']:
        view.update(动作='归档')
    else:
        view.update(状态=win['状态'],下一件='')
    return view


def _cycle_run(a):
    if a.action=='selftest':return _cycle_selftest()
    if a.action=='citytest':return _city_selftest()
    if a.action=='filingtest':return _filing_selftest()
    if a.action=='newtest':return _newdoc_selftest()
    if a.action=='daytest':return _pilot_selftest()
    binding=_auto_identity(a,inspect_only=True)
    folder=_evidencecare_path(a.folder,'dir')
    _evidencecare_path(folder/'logs','dir')
    check=_board_check
    check(not writer_pending(binding),'请先确认在途写入')
    rows=board_read(a.sheet)
    state=_board_state(rows,binding['表标识'])
    job=state['现状'].get(a.task)
    _intake_binding(binding,job)
    check(job['记录号']==a.head and _ops_job(state,binding)==job,'须为本人唯一当前任务')
    order=_order_current(state,job)
    check(not _solo_paused(state,job),'负责人已暂停')
    stage=a.action in ('preview','stage')
    check(stage or a.action=='screen' or (order and order['结果']=='连续采集'),'未见连续指令')
    left=_intake_context(a,binding,job,order,rows,folder)
    remote=_intake_remote(folder,a,binding,state,job,rows)
    gaps=_solo_attempts(folder)
    m=None if stage or a.action=='screen' else _intake_list(folder,binding,job,order)
    scan=_newdoc_scan(folder,job,gaps,m or {})
    base=dict(任务号=a.task,任务头=a.head,历史缺证数=len(gaps),实物数=len(remote['实物']),索引数=len(remote['索引']),
              未入索引数=len(remote['未登记']),未决传输数=len(remote['未决']),允许上传=False,允许直接写表=False,
              总表已更改=False,允许自动验收=False,允许提交=False,允许采集=False)
    if a.action=='screen':return {**base,**_city_screen(a,folder,job,remote)}
    if stage:return _cycle_stage(a,binding,job,folder,rows,state,base,remote,gaps,scan)
    if a.action=='closure':
        return {**base,**_closure_report(folder,binding,job,order,m,state,remote,scan,rows)}
    if a.action=='export':
        return {**base,**_newdoc_export(folder,binding,job,order,m,state,remote,scan,rows,a)}
    pins={p['版本号'] for p in m['清单']}
    selected=[x for x in scan if x['版本号'] in pins]
    view=_intake_next(folder,binding,job,order,state,remote,selected,remember=a.action=='next')
    flags=_solo_limit(binding,state,job,folder,order)
    win=_cycle_window(None,binding,job,folder,order,getattr(a,'run',None),flags,state)
    _cycle_dispatch(view,win,None if a.action=='record' else left)
    if (a.action=='record' and not win['有本轮动作'] and win['有效期内'] and
        win['检索调度']['下一编号'] and view['动作']=='收尾'):
        view.update(动作='采集',下一编号=win['检索调度']['下一编号'],下一子任务号=win['检索调度']['下一子任务号'])
    if m['格式']=='cycle-2':
        details={x['版本号']:x for x in view['明细']}
        view['新件明细']=[dict(n,归档状态=details[n['版本号']]['状态'],
                             索引记录号=details[n['版本号']].get('登记号','')) if n['版本号'] else n for n in m['新件明细']]
        view['新件已复验']=sum(n.get('归档状态')=='已复验' for n in view['新件明细'])
        view['新件统计']=dict(Counter(n.get('归档状态',n['状态']) for n in view['新件明细']))
    if a.action in ('take','record','release','lookup','scout','qualify'):
        return {**base,**_cyclesearch_run(a,binding,job,order,folder,view)}
    if a.action=='day':return _pilot_report(a,folder,binding,job,order,m,view,rows,base)
    if a.action=='report':
        _,fresh=_intake_screen(folder,binding,[x for x in scan if x['版本号'] not in pins],remote)
        view.update(下批待批准=[p['版本号'] for p in fresh],口径='按下轮空额度预览，未授予执行权')
    elif a.plan and view['下一件']:
        current=argparse.Namespace(**vars(a),version=view['下一件'],step='plan')
        view['单件计划']=_solo_run(current)
        if view['动作']=='核对原票' and not view['单件计划'].get('原运行号'):
            view.update(状态='原票不明，保留现场',动作='暂停对账',下一件='')
    return {**base,**view}


def _cycle_selftest():
    check=_board_check
    now=_board_time()
    end=_cycle_open(dict(时间=now.isoformat()),dict(小时=1),now)
    check(end[0] and not _cycle_open(dict(时间=now.isoformat()),dict(小时=1),_board_deadline(end[1]))[0],'有效期边界异常')
    win=dict(检索调度=dict(下一编号='检索日志:S0001',下一子任务号=''),允许新增归档候选=True,本轮已发=0,本轮已查=0)
    for mode,left,action in [('待归档',600,'归档'),('核对原票',30,'核对原票'),('暂停对账',400,'暂停对账'),
                             ('待复验',600,'待复验'),('待归档',120,'收尾')]:
        view=_cycle_dispatch(dict(状态=mode,下一件='V001'),win,left)
        check(view['动作']==action,'动作顺序有误')
    win['本轮已发']=1
    check(_cycle_prefer_search(win),'未按限额轮换')
    _retryqueue_selftest()
    return dict(状态='离线通过',离线通过=True,虚构演练=True,范围='时限、回读优先、轮换、退避与收尾')
