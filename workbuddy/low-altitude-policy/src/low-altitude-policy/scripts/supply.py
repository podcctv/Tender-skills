"""Offline queue planner. Authorised deltas still require single-writer prepare and readback."""
_supply_actions=('新发','派发草稿','原单退补','关联补单')
_supply_fields='任务包号 任务号 优先级 代码 地区 开始 基准日 动作 执行端 补查组 排除组 暂缓组 关联任务 关联记录 依据'.split()


def _supply_parser(sub):
    p=sub.add_parser('supply',help='排队、补单和按组分发').add_subparsers(dest='action',required=True)
    for name in ('preview','stage','open','demo'):
        q=p.add_parser(name)
        q.add_argument('--out',type=Path,required=True)
        if name=='demo':continue
        q.add_argument('--sheet',type=Path,required=name!='preview')
        q.add_argument('--table-id',required=name!='preview')
        if name in ('stage','open'):
            for k in ('workspace','facts'):q.add_argument('--'+k,type=Path,required=True)
            q.add_argument('--task',required=True)
        if name=='open':
            q.add_argument('--run',required=True)
            q.add_argument('--head',required=True)
            continue
        q.add_argument('--manifest',required=True,type=Path)
        q.add_argument('--batch',action='append',type=Path,default=[])
        q.add_argument('--link',action='append',default=[],help='补发对应的 任务包号=原任务号@最新记录号')
        q.add_argument('--to',help='参与本轮的已登记成员，逗号分隔')
        q.add_argument('--capacity',type=int,default=1)
        q.add_argument('--limit',type=int,default=20)
        q.add_argument('--roster',type=Path,help='区域和个人上限 JSON')
        if name=='stage':
            q.add_argument('--human',action='store_true',required=True)
            q.add_argument('--approval',required=True,help='负责人选定的单条核对码')


def _supply_roster(a,state):
    check=_board_check
    check(1<=a.limit<=500 and 1<=a.capacity<=100,'每轮建议数 1 至 500，每人未结上限 1 至 100')
    people=state['人员']
    check(not (a.roster and a.to),'请选择一种名单方式')
    if a.roster:
        roster=read(_guard_path(a.roster))
        check(isinstance(roster,dict) and roster,'名单为空或结构不符')
    else:
        who=[x.strip() for x in a.to.split(',')] if a.to is not None else sorted(people)
        check(len(set(who))==len(who),'执行端重复')
        roster={w:{'上限':a.capacity,'区域':['000000']} for w in who}
    areas=_catalog(2026)[1]
    for who,rule in roster.items():
        check(who in people and isinstance(rule,dict) and set(rule)=={'上限','区域'}
              and count(rule['上限']) and rule['上限']<=100 and isinstance(rule['区域'],list) and rule['区域']
              and all(isinstance(c,str) and c not in _CAT_OUT and (c in areas or c=='000000') for c in rule['区域']),
              '须使用已登记成员、0至100的未结上限和有效区域代码')
    return roster


def _supply_links(items,links,jobs):
    linked={};used=set();keys={r['任务号']:r for r in items}
    for text in links:
        key,sep,rest=text.partition('=')
        job,at,head=rest.partition('@')
        row=jobs.get(job)
        _board_check(sep and at and key in keys and key not in linked and row and job not in used and
                     head==row['记录号'] and _region_path(row['地区'])==keys[key]['地区'],
                     '关联编号重复、非同一地区或已换任务头，请重新核实')
        linked[key]=row;used.add(job)
    return linked


def _supply_history(rows):
    # Assignment metadata survives claim/renew without relying on user-written summaries.
    history={}
    chain=[r for r in rows if r['类型']=='任务' and r['动作'] in ('退回','发布') and r['数据']]
    for r in sorted(chain,key=lambda r:int(r['轮次'])):
        meta=json.loads(r['数据'])
        if isinstance(meta,dict) and '检索范围' in meta:
            card=meta['检索范围']
            _supply_card_check(card,r)
            prior=history.get(r['任务号'])
            _board_check(not prior or (all(prior[k]==card[k] for k in ('代码','地区','开始','基准日'))
                         and set(card['检索组'])<=set(prior['检索组'])),'退补范围不得扩大')
            history[r['任务号']]=card
    return history


def _supply_card(t,groups,diag):
    return dict(任务包号=t['任务号'],代码=t['代码'],地区=t['地区'],开始=t['开始'],基准日=t['基准日'],
                原组=t['检索组'],检索组=sorted(groups),诊断号=diag)


def _supply_card_check(c,r):
    _board_check(isinstance(c,dict) and set(c)==set('任务包号 代码 地区 开始 基准日 原组 检索组 诊断号'.split()),'排程记录格式错误')
    groups=c['检索组']; source=c['原组']
    _board_check(c['地区']==_region_path(r['地区']) and iso(c['开始']) and iso(c['基准日']) and
                 '2023-01-01'<=c['开始']<=c['基准日']<='2026-12-31' and
                 isinstance(source,list) and isinstance(groups,list) and groups and
                 groups==sorted(set(groups)) and source==sorted(set(source)) and set(groups)<=set(source)
                 and set(source)<=_guide_terms().keys()-{'通用'} and {'X1','X2'}<=set(source)
                 and _territory_id(c['代码'],c['地区'],c['开始'],c['基准日'],source)==c['任务包号']
                 and all(_catalog(y)[1].get(c['代码'])==c['地区'] for y in range(max(2023,iso(c['开始']).year-1),iso(c['基准日']).year+1))
                 and c['代码'] not in _CAT_OUT and re.fullmatch('[a-f0-9]{20}',c['诊断号']),'原排程范围或组别不符')


def _supply_parts(t,gaps):
    todo=[];skip=[];wait=[];keys=[];reasons=set();covered=True
    for g in t['检索组']:
        key=(t['地区'],g)
        row=gaps.get(key,{}).get((t['开始'],t['基准日']))
        overlap=any(start<=t['基准日'] and end>=t['开始'] and (start,end)!=(t['开始'],t['基准日'])
                    for start,end in gaps.get(key,{}))
        if overlap:
            wait.append(g);reasons.add('时窗交叉，先划清范围')
            continue
        if not row:
            todo.append(g);covered=False
            continue
        keys.extend(row['来源诊断号'])
        if row['已完成']:skip.append(g)
        elif row['可补发']:
            todo.append(g)
            reasons.update(row['原因'])
        else:
            wait.append(g)
            reasons.update(row['暂缓'])
    return todo,skip,wait,covered,digest(sorted(set(keys))),sorted(reasons)


def _supply_compute(a,items,rows,gap,now):
    check=_board_check
    state=_board_state(rows,a.table_id) if rows else dict(负责人='',人员={},现状={},待发={})
    roster=_supply_roster(a,state)
    live=state['现状'];boss=state['负责人']
    links=_supply_links(items,a.link,live)
    historical=_supply_history(rows)
    loads=Counter();by_area={}
    for r in list(live.values())+list(state['待发'].values()):
        area=_region_path(r['地区'])
        by_area.setdefault(area,[]).append(r)
        if r['状态'] not in ('已通过','待发布'):loads[r['执行端']]+=1
    base_load=dict(loads);reserved=set();out=[];selected=0
    def match(rule,t):
        if not rule or not rule['上限']:return -1
        paths=_catalog(2026)[1]
        return max((0 if code=='000000' else paths[code].count('/')+1 for code in rule['区域']
                    if code=='000000' or t['地区']==paths[code] or t['地区'].startswith(paths[code]+'/')),default=-1)
    def choose(t):
        pool=[]
        for w,rule in roster.items():
            cap=rule['上限']
            if not cap or loads[w]>=cap:continue
            depth=match(rule,t)
            if depth>=0:pool.append((-depth,loads[w]/cap,loads[w],w==boss,w))
        return min(pool)[-1] if pool else ''
    gaps={}
    for entry in gap['明细']:
        k=(_region_path(entry['地区']),entry['检索组'])
        gaps.setdefault(k,{})[(entry['开始'],entry['基准日'])]=entry
    snap=_fp(rows)
    matched=set()
    for t in items:
        key=t['任务号'];area=t['地区'];task=key
        todo,skip,wait,covered,diag,notes=_supply_parts(t,gaps)
        for g in t['检索组']:matched.add((area,g,t['开始'],t['基准日']))
        diag=digest([diag,key,todo,skip,wait])
        card=_supply_card(t,todo,diag)
        actor='';source=links.get(key)
        context=by_area.get(area,[])
        open_jobs=[r for r in context if r['状态'] not in ('待发布','已通过')]
        drafts=[r for r in context if r['状态']=='待发布']
        accepted=[]
        for r in context:
            if r['状态']!='已通过':continue
            info=historical.get(r['任务号'])
            if info and (info['开始']>t['基准日'] or info['基准日']<t['开始']):continue
            accepted.append(r)
        job=open_jobs[0] if len(open_jobs)==1 else None
        reason='';action='暂缓';candidate=''
        if t['需核区划']:reason='区划边界待核'
        elif area in reserved:reason='本轮同地区已安排'
        elif len(open_jobs)>1:reason='同区有多个活动任务，核实旧路径'
        elif job and job['状态'] not in ('受阻','待验收'):
            source=job;actor=job['执行端']
            if job['状态']=='执行中':
                action='原端恢复' if _board_deadline(job['期限'])<=now else '原端续做'
            elif (now-_board_deadline(job['时间'])).total_seconds()>=7200:action='核原回执'
            else:action='等待领取'
            reason='禁止重复领取、超时另派或覆盖原断点'
        elif wait:reason='存在冲突或受限组，先核实 '+','.join(wait)
        elif not todo:action='跳过';reason='本批组别本地核齐，仍按总表独立验收'
        elif job:
            if source!=job or not covered:reason='退补须完整同窗批次并以 --link 核实原任务头'
            elif match(roster.get(job['执行端']),t)<0:reason='原端不在本轮可用名单，保留任务待核'
            else:candidate='原单退补';task=job['任务号'];actor=job['执行端']
        elif source and source['状态']!='已通过':reason='最新状态不允许补查'
        elif accepted:
            if source not in accepted or not covered:reason='已有验收历史，补单须完整同窗批次并以 --link 核实原任务头'
            else:
                child=_followup(source,'缺口复查',diag,now.isoformat())['任务号']
                task=child
                draft=state['待发'].get(child)
                if child in live:reason='此验收记录已有补单，须核对最新一轮'
                elif draft:
                    meta=json.loads(draft.get('数据') or '{}')
                    if (meta.get('原通过记录')!=source['记录号'] or draft['证据']!=diag or len(drafts)!=1
                            or meta.get('检索范围')!=card or draft['评语']!=_territory_text(t['代码'],area,t['开始'],t['基准日'],todo)):
                        reason='原补单与当前证据不符或同区有其他草稿'
                    else:candidate='派发草稿';source=draft
                elif drafts:reason='同区已有其他草稿'
                else:candidate='关联补单'
        elif source:reason='关联任务时间窗不吻合'
        elif drafts:
            if len(drafts)==1 and drafts[0]['任务号']==key and drafts[0]['任务内容']==t['任务要求'] and drafts[0]['优先级']==t['优先级'] and not skip:
                candidate='派发草稿';source=drafts[0]
            else:reason='同区有待发草稿，先核实其原范围'
        elif key in live or key in state['待发']:reason='任务号冲突'
        elif rows:candidate='新发'
        else:action='未比表';reason='仅统计离线工作量'
        if candidate:
            parent=links.get(key,source)
            if parent and parent['任务号'] in historical:
                prior=historical[parent['任务号']]
                if any(prior[k]!=card[k] for k in ('代码','地区','开始','基准日')) or not set(todo)<=set(prior['检索组']):
                    candidate='';reason='不得扩大原任务范围'
            if candidate and selected>=a.limit:reason='已达本轮上限'
            elif candidate:
                if candidate in ('新发','派发草稿'):actor=choose(t)
                if not actor and candidate!='关联补单':reason='区域未匹配、成员暂停或未结已达上限'
                else:
                    action=candidate;reserved.add(area);selected+=1
                    if candidate in ('新发','派发草稿'):loads[actor]+=1
        item=dict(任务包号=key,任务号=task,优先级=(source or t)['优先级'],代码=t['代码'],地区=area,开始=t['开始'],
                  基准日=t['基准日'],动作=action,执行端=actor,补查组=todo,排除组=skip,暂缓组=wait,
                  关联任务=source['任务号'] if source else '',关联记录=source['记录号'] if source else '',
                  依据=reason or '、'.join(notes) or '未查组合',诊断号=diag)
        if action in _supply_actions:
            item['核对码']=digest([snap,roster,card,item,gap['诊断号'],a.limit])
        out.append(item)
    outside=sum((_region_path(x['地区']),x['检索组'],x['开始'],x['基准日']) not in matched for x in gap['明细'])
    totals=dict(任务包数=len(out),计划组合=sum(len(t['检索组']) for t in items),动作统计=dict(Counter(x['动作'] for x in out)),
                需查组=sum(len(i['补查组']) for i in out),已核排除组=sum(len(i['排除组']) for i in out),
                暂缓组=sum(len(i['暂缓组']) for i in out),本轮建议=selected,未匹配批次组=outside,待定位=len(gap['待定位']),
                已比对总表=bool(rows),演练=any(x['演练'] for x in gap['明细']),实际发布=0,总表已更改=False)
    check(totals['计划组合']==sum(totals[k] for k in ('需查组','已核排除组','暂缓组')),'组数守恒失败')
    return dict(汇总=totals,明细=out,负载=[dict(执行端=w,原未结=base_load.get(w,0),建议后未结=loads[w],上限=v['上限']) for w,v in roster.items()])

def _supply_fresh(rows,row,meta):
    check=_board_check
    check(meta['排程快照']==_fp(rows),'已重新导出不同总表，先重算排程')
    table=json.loads(next(r for r in rows if r['类型']=='配置')['数据'])['表标识']
    state=_board_state(rows,table)
    check(row['操作端']==state['负责人'],'仅负责人可下发')
    card=meta['检索范围']
    _supply_card_check(card,row)
    if row['动作']=='发布':
        cap=meta['未结上限']
        held=[r for r in state['现状'].values() if r['状态']!='已通过']
        check(count(cap) and 1<=cap<=100 and sum(r['执行端']==row['执行端'] for r in held)<cap,
              '成员未结容量不足')
        check(not any(_region_path(r['地区'])==card['地区'] for r in held),'同一地区已有任务')
        draft=state['待发'].get(row['任务号'])
        if draft:
            check(draft['记录号']==meta['关联记录'],'原草稿已变化')
            draft_info=json.loads(draft['数据'] or '{}')
            if '原通过记录' in draft_info:
                check(draft_info.get('检索范围')==card and draft['证据']==card['诊断号'],'补单与批准范围不符')
        else:
            check(row['任务号']==card['任务包号'] and row['任务内容']==_territory_text(
                card['代码'],card['地区'],card['开始'],card['基准日'],card['检索组']),'下发范围与任务内容不符')
    elif row['动作']=='退回':
        prev=state['现状'][row['任务号']]
        check(prev['状态'] in ('受阻','待验收') and prev['记录号']==row['上一记录']==meta['关联记录'],
              '原记录变化，不能退回')
    else:
        check(row['动作']=='提议' and meta.get('原通过记录')==meta['关联记录'] and row['证据']==card['诊断号']
              and row['评语']==_territory_text(card['代码'],card['地区'],card['开始'],card['基准日'],card['检索组']),
              '关联补单与验收或批准范围不符')


def _supply_event(item,t,rows,state,cap,stamp):
    action=item['动作'];who=state['负责人'];source=item['关联任务']
    card=_supply_card(t,item['补查组'],item['诊断号'])
    task=item['任务号']
    meta=dict(排程快照=_fp(rows),检索范围=card,关联记录=item['关联记录'])
    text=_territory_text(card['代码'],card['地区'],card['开始'],card['基准日'],card['检索组'])
    if action in ('新发','派发草稿'):
        draft=state['待发'].get(task)
        if draft:text=draft['任务内容']
        row=_board_event(类型='任务',任务号=task,时间=stamp,地区=t['地区'],操作端=who,动作='发布',状态='待领取',
            执行端=item['执行端'],优先级=item['优先级'],任务内容=text,轮次='1',数据={**meta,'未结上限':cap})
    elif action=='原单退补':
        prev=state['现状'][source]
        row=_board_event(**{**prev,'记录号':'','上一记录':prev['记录号'],'评语':'退回补缺 '+text+' 诊断 '+item['诊断号'],
                            '状态':'退回待补','动作':'退回','操作端':who,'时间':stamp,'轮次':str(int(prev['轮次'])+1),'数据':meta})
    else:
        _board_check(action=='关联补单','当前项不允许发布')
        child=_followup(state['现状'][source],text,item['诊断号'],stamp)
        row=_board_event(**{**child,'记录号':'','数据':{**json.loads(child['数据']),**meta}})
    _dispatch_fresh(rows,row)
    _board_state(rows+[row],state['配置']['表标识'])
    return row


def _supply_unwrap(a,binding,rows,state):
    check=_board_check
    job=_board_current(state,binding['节点'],a.task,a.head)
    card=_supply_history(rows).get(a.task)
    check(card,'非本版范围单，请核原任务和断点')
    root,node=_collab_home(readonly=True)
    scope=_auto_scope(binding)
    slot=_fp([scope,job['任务号'],job['轮次']])
    def verify(con):
        now=_board_time().timestamp()
        record=con.execute('SELECT lease,until_at FROM runs WHERE scope=?',(scope,)).fetchone()
        check(record and record[0]==a.run and record[1]>now and
              con.execute('SELECT lease,head FROM grants WHERE scope=?',(scope,)).fetchone()==(a.run,a.head),
              '请先在当前设备获准开工')
        end=_segment_end(con,scope,a.run,a.head)
        check(end is None or end>now,'分段已过期')
        check(not con.execute('SELECT 1 FROM checkpoints WHERE slot=?',(slot,)).fetchone(),'已有断点，使用原批次')
        check(not con.execute('SELECT 1 FROM outbox WHERE scope=?',(scope,)).fetchone(),'有回执未核，不新建批次')
    check(node==binding['节点'],'设备变化')
    _batch_path(a.workspace,a.out)
    check(a.out==a.workspace/'任务批次'/slot[:24],'须使用本轮建议批次目录')
    heads={r['记录号']:r for r in rows if r['类型']=='任务' and r['任务号']==a.task and r['轮次']==job['轮次']}
    found,hints=_batch_discover(a.workspace,binding,job,heads)
    check(not found and not hints,'存在旧批次或断点，优先核实并续做')
    _checkup_db(root,'automation.sqlite3',verify)
    check(_auto_identity(a,inspect_only=True)==binding and rows==board_read(a.sheet),'开工前回读已变化')
    return plan(argparse.Namespace(region=[card['地区']],group=card['检索组'],topic='低空政策检索与补查',
                start=card['开始'],as_of=card['基准日'],exact_region=True,exact_groups=True,mode='topic',out=a.out))


def _supply_save(out,result):
    out.mkdir(exist_ok=False,parents=True)
    def dump(name,keys,rows):
        _catalog_csv(out/(name+'.csv'),keys,(('、'.join(x[k]) if isinstance(x.get(k),list) else x.get(k,'') for k in keys) for x in rows))
    dump('派发与暂缓',_supply_fields+['诊断号','核对码'],result['明细'])
    dump('人员负载',['执行端','原未结','建议后未结','上限'],result['负载'])
    write(out/'排程预览.json',result)
    return result['汇总']


def _supply_demo(a):
    a.out.mkdir(exist_ok=False,parents=True)
    opts=_territory_opts('2024-01-01','2026-12-31',['330600'],['330600'],False,False,['Q-B02','Q-C01'],10000,False)
    tasks=_territory_build(opts)
    _territory_export(a.out/'演练清单',tasks)
    items=tasks['任务包']
    _gap_demo(a.out/'虚构批次')
    gap=_gap_merge([a.out/'虚构批次'])
    now=_board_time()
    init=_board_event(类型='配置',动作='初始化',状态='生效',时间=now.isoformat(),操作端='样例负责人',
          数据=dict(节点='a'*32,表标识='demo',目标='资料库/团队资料/演练/政策',空间标识='demo-x',根目录标识='demo-y'))
    member=_board_event(类型='成员',动作='登记',状态='待分配',操作端='样例成员',时间=now.isoformat(),数据=dict(节点='b'*32))
    args=argparse.Namespace(table_id='demo',roster=None,to=None,capacity=1,limit=5,link=[])
    rows=[init,member]
    first=_supply_compute(args,items,rows,gap,now)
    _supply_save(a.out/'第一轮',first)
    pick=next(x for x in first['明细'] if x['地区']=='浙江省/绍兴市')
    task=next(t for t in items if t['任务号']==pick['任务包号'])
    rows.append(_supply_event(pick,task,rows,_board_state(rows,'demo'),1,now.isoformat()))
    second=_supply_compute(args,items,rows,gap,now)
    _supply_save(a.out/'模拟写后重算',second)
    item=next(x for x in second['明细'] if x['地区']==pick['地区'])
    _board_check(item['动作']=='等待领取' and len(pick['补查组'])==3 and pick['排除组']==['X2'],'补查演练未通过')
    return dict(演练=True,首轮=first['汇总'],本级只查=pick['补查组'],本级排除=pick['排除组'],重算本级=item['动作'],
                再次下发同一任务=False,总表已更改=False)


def _supply_run(a):
    check=_board_check
    if a.action=='demo':return _supply_demo(a)
    check(bool(a.sheet)==bool(a.table_id),'总表和表标识成对提供')
    rows=board_read(a.sheet) if a.sheet else []
    check(not a.sheet or rows,'缺少有效的总表记录')
    if a.action=='open':
        return _supply_unwrap(a,_auto_identity(a,inspect_only=True),rows,_board_state(rows,a.table_id))
    items=_territory_load(a.manifest)
    gap=_gap_merge(a.batch) if a.batch else dict(明细=[],待定位=[],诊断号=digest([]))
    result=_supply_compute(a,items,rows,gap,_board_time())
    if a.action=='preview':return _supply_save(a.out,result)
    check(a.action=='stage' and a.human and not result['汇总']['演练'],'禁止演练入表或无授权发单')
    binding=_auto_identity(a,inspect_only=True)
    check(binding['角色']=='负责人' and not writer_pending(binding) and rows==board_read(a.sheet),
          '仅原负责人可从无在途写入的最新总表生成差量')
    item=next((x for x in result['明细'] if x['任务包号']==a.task and x.get('核对码')==a.approval),None)
    check(item and item['动作'] in _supply_actions,'核对码、任务包、人选、证据或最新总表发生变化，须重算')
    _board_remember(a.table_id,rows)
    state=_board_state(rows,a.table_id)
    t=next(x for x in items if x['任务号']==a.task)
    roster=_supply_roster(a,state)
    check(binding['多人协作'] or item['执行端'] in ('',state['负责人']),'单机模式不得向其他人派发')
    cap=roster.get(item['执行端'],{}).get('上限')
    event=_supply_event(item,t,rows,state,cap,_board_time().isoformat())
    check(_auto_identity(a,inspect_only=True)==binding and rows==board_read(a.sheet),'写前回读变化')
    board_write(a.out,[event])
    return dict(动作=event['动作'],任务号=event['任务号'],记录号=event['记录号'],差量行数=1,总表已更改=False,
                说明='须按单写者流程重新核表、prepare、追加、整表回读、confirm、verify 后再重算')
