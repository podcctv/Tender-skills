"""Append-only, non-executable task instructions on the existing 18-column board."""
_order_modes=('暂停采集','恢复常规','优先归档','指定补查')
_order_open=('待领取','退回待补','执行中')


def _order_parser(sub):
    actions=sub.add_parser('order',help='本轮任务指令，仅读取或生成差量').add_subparsers(dest='action',required=True)
    for name in ('show','stage','demo','selftest'):
        p=actions.add_parser(name,allow_abbrev=False)
        if name in ('demo','selftest'):continue
        p.add_argument('--sheet',type=Path,required=True)
        p.add_argument('--table-id',required=True)
        p.add_argument('--task',required=name=='stage')
        if name=='stage':
            for field in ('workspace','facts','out'):p.add_argument('--'+field,type=Path,required=True)
            p.add_argument('--head',required=True)
            p.add_argument('--mode',choices=_order_modes,required=True)
            p.add_argument('--object',default='')
            p.add_argument('--issue',default='')
            p.add_argument('--human',action='store_true',required=True)


def _order_current(state,job):
    """Claim, renewal and recovery may keep the assignment, return and reassignment may not."""
    if (not job or job['状态'] not in _order_open or
            state['现状'].get(job['任务号'])!=job):return None
    event=state['指令'].get(job['任务号'])
    if event and all(event[k]==job[k] for k in ('任务号','轮次','执行端')):return event
    return None


def _order_payload(job,mode,target,issue):
    _board_check(job and job['状态'] in _order_open and mode in (*_order_modes,'批量归档','连续采集'),'任务状态或指令不符')
    _board_check(isinstance(target,str) and isinstance(issue,str) and
                 (not issue or re.fullmatch('E[0-9a-f]{32}',issue)),'对象或异常号格式不符')
    if mode=='连续采集':
        _board_check(job['状态']=='执行中' and job['地区']!='统筹' and not issue and
                     (not target.startswith('C3-') or target.split('@')[0].endswith('-24')) and
                     re.fullmatch(r'(?:C1|C[23]-(?:[1-9]|1[0-9]|20))-[0-9]{1,3}-[0-9]{1,3}-[0-9]{1,3}@[a-f0-9]{64}',target),
                     '连续采集仅接受已核定范围、限额与清单号')
    elif mode=='批量归档':
        _board_check(job['状态']=='执行中' and job['地区']!='统筹' and not issue and
                     re.fullmatch('V[0-9]{3}(,V[0-9]{3}){0,19}@[a-f0-9]{64}',target),
                     '批量指令仅接受固定清单与清单号')
        ids=target.split('@')[0].split(',')
        _board_check(len(set(ids))==len(ids) and 'V000' not in ids,'批量清单编号重复或无效')
    elif mode in ('优先归档','指定补查'):
        prefix,digits=('V',3) if mode=='优先归档' else ('S',4)
        _board_check(job['地区']!='统筹' and re.fullmatch(prefix+'[0-9]{'+str(digits)+'}',target)
                     and int(target[1:])>0,'仅限本轮地区的非零版本号 V 加三位或检索编号 S 加四位')
    else:_board_check(not target,'暂停和恢复不接受对象')
    return {'任务头':job['记录号'],'对象':target,'关联异常':issue}


def _order_event(boss,job,previous,mode,payload,stamp):
    return _board_event(类型='指令',动作='下达',操作端=boss,时间=stamp,上一记录=previous,状态='生效',
                        任务号=job['任务号'],轮次=job['轮次'],执行端=job['执行端'],结果=mode,数据=payload)


def _order_duplicate(old,mode,payload):
    if not old or old['结果']!=mode:return False
    prior=json.loads(old['数据'])
    return all(prior[k]==payload[k] for k in ('对象','关联异常'))


def _order_ledger(rows,boss):
    """Validate against the task head at append time, never against a later head."""
    tasks={r['任务号'] for r in rows if r['类型']=='指令'}
    if not tasks:return {}
    check=_board_check
    heads={};latest={};issues={};owner=None
    for row in rows:
        kind=row['类型']
        if kind=='配置':owner=row['操作端']
        task=row['任务号']
        if task not in tasks:continue
        if kind=='任务':
            check(row['上一记录']==heads.get(task,{}).get('记录号',''),'指令所涉任务顺序不符，核对整表历史')
            heads[task]=row
        elif kind=='异常':
            issues[row['记录号']]=task
        elif kind=='指令':
            job=heads.get(task)
            prev=latest.get(task,{})
            if row['结果'] in ('批量归档','连续采集'):
                check(job and job['执行端']==boss,'批量指令限负责人本人任务')
            check(owner==boss and job and row['上一记录']==prev.get('记录号',''),
                  '指令须在初始化和所涉任务之后，且指令链不得分叉')
            info=json.loads(row['数据'])
            check(type(info) is dict and set(info)=={'任务头','对象','关联异常'},'指令字段不符')
            mode=row['结果']
            payload=_order_payload(job,mode,info['对象'],info['关联异常'])
            check(not info['关联异常'] or issues.get(info['关联异常'])==task,'只能关联本任务先前已回读的异常记录号')
            stamp=_board_deadline(row['时间'])
            check(stamp>=_board_deadline(job['时间']) and (not prev or stamp>=_board_deadline(prev['时间'])),
                  '指令时间不得早于任务或上条指令')
            check(row==_order_event(boss,job,prev.get('记录号',''),mode,payload,row['时间']),
                  '指令越权、任务头过期、对象或字段不符')
            active=_order_current({'现状':heads,'指令':latest},job)
            check(not _order_duplicate(active,mode,payload),'已存在相同有效指令，禁止重复写入')
            if active and active['结果']=='暂停采集':
                check(mode=='恢复常规','暂停后须先由负责人恢复常规')
            if mode=='恢复常规':
                check(active and active['结果']!='恢复常规','本轮无需恢复常规')
            latest[task]=row
    return latest


def _order_stage(a,rows,state,job):
    check=_board_check
    check(a.human is True and a.out and job and job['记录号']==a.head,'需负责人明确批准和当前完整任务头')
    owner=_auto_identity(a,inspect_only=True)
    check(owner['角色']=='负责人' and owner['节点']==state['人员'][state['负责人']]
          and not writer_pending(owner) and rows==board_read(a.sheet),'仅原负责人可从无在途写入的最新总表生成指令')
    _board_remember(a.table_id,rows)
    latest=state['指令'].get(a.task,{})
    active=_order_current(state,job)
    payload=_order_payload(job,a.mode,a.object,a.issue)
    info=dict(任务号=a.task,任务头=a.head,总表已更改=False,允许直接写表=False,允许开工=False)
    if _order_duplicate(active,a.mode,payload):
        return dict(info,状态='已有相同有效指令，不生成差量',差量行数=0,记录号=[active['记录号']])
    event=_order_event(state['负责人'],job,latest.get('记录号',''),a.mode,payload,_board_time().isoformat())
    _board_state(rows+[event],a.table_id)
    board_write(a.out,[event])
    return dict(info,状态='仅生成管理差量，须单行写入并回读',差量行数=1,差量含表头=True,
                差量文件=str(a.out),记录号=[event['记录号']])


def _order_demo():
    boss='演练负责人'
    stamp='2030-01-01T08:00:00+08:00'
    rows=[_board_event(类型='配置',动作='初始化',操作端=boss,时间=stamp,
            数据=dict(节点='a'*32,表标识='demo',目标='资料库/团队资料/演练/政策',空间标识='demo-x',根目录标识='demo-y'))]
    job=_board_event(类型='任务',任务号='DEMO',地区='示例省/演示市',轮次='1',执行端=boss,操作端=boss,
                     优先级='P0',任务内容='离线演练',动作='发布',状态='待领取',时间=stamp)
    rows.append(job)
    actions=[]
    for mode,target in [('暂停采集',''),('恢复常规',''),('指定补查','S0001'),('优先归档','V002')]:
        prior=rows[-1]['记录号'] if actions else ''
        rows.append(_order_event(boss,job,prior,mode,_order_payload(job,mode,target,''),stamp))
        current=_order_current(_board_state(rows,'demo'),job)
        _board_check(current==rows[-1],'指令回放失败')
        actions.append(mode)
    claim=_board_event(**{**job,'记录号':'','上一记录':job['记录号'],'动作':'领取','状态':'执行中',
                         '期限':'2030-01-01T10:00:00+08:00'})
    rows.append(claim)
    inherited=_order_current(_board_state(rows,'demo'),claim)
    moved=_board_event(**{**job,'记录号':'','上一记录':claim['记录号'],'动作':'改派','轮次':'2','评语':'仅演练换轮'})
    rows.append(moved)
    _board_check(inherited==rows[-3] and not _order_current(_board_state(rows,'demo'),moved),'指令轮次隔离失败')
    return dict(指令自检='通过',虚构演练=True,演练动作=actions,领取继承=True,换轮失效=True,
                总表已更改=False,允许开工=False,允许直接写表=False)


def _order_run(a):
    if a.action in ('demo','selftest'):return _order_demo()
    rows=board_read(a.sheet)
    state=_board_state(rows,a.table_id)
    jobs=state['现状']
    if a.action=='stage':return _order_stage(a,rows,state,jobs.get(a.task))
    _board_check(a.action=='show','未知指令操作')
    _,node=_collab_home(readonly=True)
    actor=next((name for name,uid in state['人员'].items() if uid==node),None)
    _board_check(actor,'本机未登记')
    # Count only observed rows after the active order. Neither renewal nor feedback proves delivery.
    feedback={}
    for event in rows:
        task=event['任务号']
        if event['类型']=='指令':
            feedback[task]=dict(原件登记数=0,原件记录号=[],异常记录数=0,异常明细数=0,异常代码统计={},续期数=0)
            continue
        if task not in feedback:continue
        observed=feedback[task]
        if event['类型']=='原件':
            observed['原件登记数']+=1
            observed['原件记录号'].append(event['记录号'])
        elif event['类型']=='异常':
            observed['异常记录数']+=1
            counts=observed['异常代码统计']
            for detail in json.loads(event['数据'])['明细']:
                observed['异常明细数']+=1
                code=detail['代码']
                counts[code]=counts.get(code,0)+1
        elif event['类型']=='任务' and event['动作']=='续期':
            observed['续期数']+=1
    visible=[]
    for task,job in sorted(jobs.items()):
        if a.task is not None and task!=a.task:continue
        if actor!=state['负责人'] and actor!=job['执行端']:continue
        row=_order_current(state,job)
        data=json.loads(row['数据']) if row else {}
        visible.append(dict(任务号=task,任务头=job['记录号'],轮次=job['轮次'],状态=job['状态'],
                            指令=row['结果'] if row else None,指令记录号=row['记录号'] if row else None,
                            对象=data.get('对象'),关联异常=data.get('关联异常'),指令后同任务记录=feedback.get(task) if row else None))
    _board_check(a.task is None or visible,'未找到本机可见任务')
    return dict(任务=visible,当前指令数=sum(bool(r['指令']) for r in visible),
                总表已更改=False,允许开工=False,允许直接写表=False,说明='仅展示输入快照，仍须核实实时总表和本人任务许可')
