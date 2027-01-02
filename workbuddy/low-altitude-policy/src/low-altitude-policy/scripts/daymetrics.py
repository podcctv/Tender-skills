"""Read-only rates for one approved local cycle and a half-open reporting interval."""


def _daymetrics_rate(n,d,excluded,**extra):
    _board_check(0<=n<=d,'指标计数不一致，请复核原始记录')
    return dict(分子=n,分母=d,比率=round(n/d,4) if d else None,
                排除原因=dict(sorted(excluded.items())),**extra)


def _daymetrics_slots(job,order,m,heads,wanted):
    """Ordinary visits do not carry an order ID. Authenticate the issuer's private ticket."""
    if not wanted:return {}
    root,_=_collab_home(readonly=True)
    slots={}
    until=_cycle_open(order,m,_board_deadline(order['时间']))[1]
    fixed=dict(归属=m['归属'],指令号=order['记录号'],指令截止=until,范围号=m['范围号'],
               栏目区键=_fp(['栏目',job['地区']]))
    for path in root.glob('cycle-column-*.json'):
        if not re.fullmatch(r'cycle-column-[a-f0-9]{64}\.json',path.name):continue
        try:
            if _evidencecare_stat(path)[2]>65536:continue
            slot=read(path)
            nonce=slot['采集号']
            if nonce not in wanted or slot['任务头'] not in heads:continue
            owner=hashlib.sha256(slot['原运行号'].encode()).hexdigest()
            identity=dict(fixed,任务头=slot['任务头'],本机轮=slot['本机轮'])
            if (not identity['本机轮'] or any(slot[k]!=v for k,v in fixed.items()) or
                path.name!='cycle-column-'+owner+'.json' or slot['持有摘要']!=owner or
                nonce!=_fp([identity,owner,slot['快照号'],slot['编号'],slot['子任务号']])[:32]):continue
            slots[nonce]=slot
            if len(slots)==len(wanted):break
        except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError):
            # An unrelated damaged file cannot certify a visit, or disclose its path.
            continue
    return slots


def _daymetrics_observed(folder,scope,entry,cache):
    """Replay the frozen observation written by cycle record, then verify response bytes."""
    derived=('记录号','登记时间','依据号','摘要值','新件凭据','新件指令','新件版本')
    raw={k:v for k,v in entry.items() if k not in derived}
    original=dict(范围号=scope,记录=[raw])
    copy=folder/'logs'/('cycle-observation-'+_fp(original)+'.json')
    try:
        return (read(_evidencecare_path(copy))==original and
                _evidencecare_match(folder,entry,scope=scope,cache=cache))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError):
        return False


def _daymetrics_attempts(folder,job,order,m,heads,history,start,end):
    """Count one committed ticket once, even if replay of its evidence subsequently fails."""
    excluded=Counter()
    queue=[]
    prior=set()
    for key,base in m['起始次数'].items():
        visits=history.get(key,[])
        _board_check(len(visits)>=base,'尝试基线回退，请核实原断点')
        prior.update(v['摘要值'] for v in visits[:base])
        for entry in visits[base:]:
            try:stamp=_board_deadline(entry['登记时间'].replace('Z','+00:00'))
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                excluded['登记时间待核']+=1
                continue
            if stamp>=end or not _cycle_open(order,m,stamp)[0]:
                excluded['窗口或授权期外']+=1
                continue
            if entry.get('新件指令',order['记录号'])!=order['记录号']:
                excluded['其他指令']+=1
                continue
            queue.append((stamp,entry))
    wanted={e['采集号'] for _,e in queue if isinstance(e.get('采集号'),str)}
    slots=_daymetrics_slots(job,order,m,heads,wanted)
    sealed={note['尝试记录号'] for note in m.get('新件明细',[])}
    records={};cache={};seen=set()
    totals=Counter()
    for stamp,entry in sorted(queue,key=lambda x:x[0]):
        nonce=entry.get('采集号')
        slot=slots.get(nonce) if isinstance(nonce,str) else None
        bound=bool(slot and entry['编号']==slot['编号'] and entry.get('子任务号','')==slot['子任务号']
                   and heads[slot['任务头']][0]<=stamp<heads[slot['任务头']][1])
        # A separately sealed discovery still establishes the original denominator.
        if not bound and entry['记录号'] not in sealed:
            excluded['本机栏目票或持有记录不符']+=1
            continue
        if nonce in seen:
            excluded['重复采集号']+=1
            continue
        seen.add(nonce)
        sha=entry['摘要值']
        if stamp<start:
            prior.add(sha)
            excluded['窗口或授权期外']+=1
            continue
        if not bound:totals['缺栏目票']+=1
        proof=bound and _daymetrics_observed(folder,m['范围号'],entry,cache)
        result=entry['结果']
        totals[result]+=1
        if not proof:totals['缺证']+=1
        if result=='进展' and proof:
            totals['同证据进展' if sha in prior else '有效']+=1
        prior.add(sha)
        records[entry['记录号']]=(stamp,entry,proof)
    rate=_daymetrics_rate(totals['有效'],len(records),excluded,
            进展数=totals['进展'],无新增数=totals['无新增'],受阻数=totals['受阻'],
            缺证数=totals['缺证'],其中缺栏目票数=totals['缺栏目票'],重复进展数=totals['同证据进展'],
            口径='可归属本令的已登记尝试中，进展且栏目票、观察副本和响应可回放、内容摘要首次出现的占比。受阻、无新增和缺证保留在分母。')
    return rate,records


def _daymetrics_index(rows,offset,job,heads,start,end):
    """Exclude existing policies and reused bytes even if the old row belongs to another task."""
    index={};known=set();hashes=set();nodes=set()
    for i,row in enumerate(rows):
        if row['类型']!='原件':continue
        payload=json.loads(row['数据'])
        doc=payload['文件']
        key,sha,node=row['结果'],doc['摘要值'],doc['文件标识']
        stamp=_board_deadline(row['时间'])
        reason=''
        if (i<=offset or row['上一记录'] or key in known or sha in hashes or node in nodes):
            reason='存量、改版或复用'
        elif (row['任务号']!=job['任务号'] or row['轮次']!=job['轮次'] or
              row['操作端']!=job['执行端'] or payload['领取记录'] not in heads):
            reason='其他任务、轮次或执行端'
        elif not start<=stamp<end:reason='索引不在窗口或授权期'
        elif (row['动作']!='登记' or row['状态']!='已回读' or doc.get('附件标识')
              or doc.get('已核') is not True or not doc['远端路径'].lower().endswith('.pdf')):
            reason='非已回读独立主件'
        known.add(key)
        hashes.add(sha)
        nodes.add(node)
        index[key]=(row,doc,stamp,reason)
    return index


def _daymetrics_new(folder,job,order,m,view,records,index):
    """Use the frozen, initially qualified cohort. Later damage cannot shrink its denominator."""
    excluded=Counter()
    pending=Counter()
    cases={c['尝试']['记录号']:c for c in m.get('新件',[])}
    notes={n['尝试记录号']:n for n in view.get('新件明细',[])}
    current={}
    if cases:
        ids=[c['条目']['锁定']['版本号'] for c in cases.values()]
        scan=_newdoc_scan(folder,job,_solo_attempts(folder),m,only=ids)
        current={x['版本号']:x for x in scan}
    total=0;closed=0;seen=set()
    for note in m.get('新件明细',[]):
        rid=note['尝试记录号']
        if rid not in records:
            excluded['非本窗已确认尝试']+=1
            continue
        if note['状态']!='已核待归档':
            reason=note['状态']
            excluded[reason if reason in ('复用','已有本地件','隔离','待另批') else '核验未通过']+=1
            continue
        stamp,entry,proof=records[rid]
        case=cases.get(rid)
        if (not case or case['尝试']!=entry or entry.get('新件指令')!=order['记录号']
            or entry['结果']!='进展' or case['条目']['指令']!=order['记录号']):
            excluded['新件凭据或尝试不符']+=1
            continue
        pin=case['条目']['锁定']
        vid=pin['版本号']
        if vid in seen:
            excluded['版本重复']+=1
            continue
        seen.add(vid)
        total+=1
        detail=notes.get(rid,{})
        target=index.get(pin['政策键'])
        if not proof or not _intake_match(pin,current.get(vid)):
            reason='新件材料或证据复核未通过'
        elif detail.get('版本号')!=vid or detail.get('归档状态')!='已复验':
            state=detail.get('归档状态')
            reason=state if state in ('待归档','待复验','核对原票','暂停对账','隔离') else '未取得复验结论'
        elif not target:reason='未见真实索引'
        else:
            row,doc,indexed,reason=target
            # The board has second precision. The visit journal can carry microseconds.
            if not reason and (indexed<stamp.replace(microsecond=0) or row['记录号']!=detail.get('索引记录号')
                    or any(doc[k]!=pin[k] for k in ('摘要值','大小'))
                    or any(doc.get(k)!=case['条目']['版本'].get(k)
                           for k in ('发文地区','制发机关','标题','本件文号','原文链接'))):
                reason='索引与新件不符'
            if not reason and not _intake_marker(folder,order,pin,row):reason='缺少双份复验凭据'
        if reason:pending[reason]+=1
        else:closed+=1
    return _daymetrics_rate(closed,total,excluded,未计入库原因=dict(sorted(pending.items())),
             原清单件数=len(m['清单'])-len(cases),
             口径='窗口内核验合格的新件中，在窗口和指令有效期内新增主件索引、读取时已独立复验的占比。复验凭据无独立时间戳。')


def _daymetrics_issues(rows,job,m,heads,start,end):
    """Count actual board details, never packet counts or local alert suppression counters."""
    seen=set();causes=Counter();types=Counter();repeats=Counter();excluded=Counter()
    packages=0
    allowed=set(m['检索组'])
    for row in rows:
        if (row['类型']!='异常' or row['任务号']!=job['任务号'] or row['轮次']!=job['轮次']
                or row['操作端']!=job['执行端']):continue
        body=json.loads(row['数据'])
        if body['持有记录'] not in heads:continue
        when=_board_deadline(row['时间'])
        counted=False
        for detail in body['明细']:
            kind=detail['类别']
            if not start<=when<end:
                excluded['窗口或授权期外']+=1
                continue
            if kind not in ('异常','报错'):
                excluded[kind if kind in ('已恢复','审计提示') else '其他类别']+=1
                continue
            event=detail['事件号']
            if event in seen:
                excluded['重复事件号']+=1
                continue
            seen.add(event)
            location=' '.join(detail['位置'].split())
            groups=set(re.findall(r'(?<![A-Za-z0-9])S[0-9]{4}(?![0-9])',location))
            if groups and not groups<=allowed:
                excluded['非本令检索组']+=1
                continue
            # The discovery alert suffix identifies a page/review, not a different search group.
            if detail['代码'].startswith('NEW_') and re.fullmatch('S[0-9]{4}-[a-f0-9]{16}',location):
                location=location[:5]
            normalized=dict(detail,位置=location,摘要=' '.join(detail['摘要'].split()))
            cause=_issue_cause(normalized)
            if causes[cause]:repeats[kind]+=1
            causes[cause]+=1
            types[kind]+=1
            counted=True
        packages+=int(counted)
    total=sum(types.values())
    return _daymetrics_rate(total-len(causes),total,excluded,
            原因组数=len(causes),重复原因组数=sum(n>1 for n in causes.values()),涉及表行数=packages,
            明细分类=dict(sorted(types.items())),重复分类=dict(sorted(repeats.items())),
            口径='按总表记录时间筛选报错和异常明细，按事件号去重。同类别、环节、代码、摘要和位置首条以外计重复。忽略命令报错时间和新件隔离位置的摘要后缀，保留检索组。本机合并提醒不计。')


def _daymetrics_measure(folder,job,order,m,view,rows,start,end):
    """Inputs are an authenticated cycle report, expanded manifest and validated board snapshot."""
    from datetime import timedelta
    check=_board_check
    check(start.utcoffset() is not None and end.utcoffset() is not None and start<end,'统计窗口须含时区且起点早于终点')
    offset=next((i for i,r in enumerate(rows) if r==order),None)
    latest=next((r for r in reversed(rows) if r['类型']=='任务' and r['任务号']==job['任务号']),None)
    check(offset is not None and latest==job and order['结果']=='连续采集' and job['状态']=='执行中' and
          all(order[k]==job[k] for k in ('任务号','轮次','执行端')) and
          view.get('任务号',job['任务号'])==job['任务号'] and view.get('任务头',job['记录号'])==job['记录号'] and
          view['清单号']==(m.get('原清单号') or _fp(m))==json.loads(order['数据'])['对象'].split('@')[1] and
          not any(r['类型']=='指令' and r['任务号']==job['任务号'] for r in rows[offset+1:]),
          '统计指令或任务头不符')
    heads={r['记录号']:(_board_deadline(r['时间']),_board_deadline(r['期限']))
           for i,r in enumerate(rows) if r['类型']=='任务' and r['状态']=='执行中'
           and (i>offset or r['记录号']==m['任务头']) and
           all(r[k]==job[k] for k in ('任务号','轮次','执行端','地区'))}
    check(m['任务头'] in heads and job['记录号'] in heads,'任务持有记录缺失')
    issued=_board_deadline(order['时间'])
    until=issued+timedelta(hours=m['小时'])
    start=max(start,issued)
    end=min(end,until,_board_time()+timedelta(seconds=1))
    before=_efficiency_stamp(folder)
    plan=read(_guard_path(folder/'plan.json'))
    data=read(_guard_path(folder/'results.json'))
    own={t['任务号'] for t in plan['地区与检索组'] if t['地区']==job['地区']}
    check(plan['范围号']==data['范围号']==m['范围号']==_evidencecare_scope(folder)
          and not plan.get('演练') and not data.get('演练') and set(m['检索组'])<=own,'批次或检索组范围不符')
    _,history,_,_,_=_efficiency_journal(folder,plan,data,True)
    count=sum(len(history.get(k,[]))-base for k,base in m['起始次数'].items())
    check(view['本轮调度']['累计已查']==count,'采集快照与当前尝试计数不一致')
    attempts,records=_daymetrics_attempts(folder,job,order,m,heads,history,start,end)
    index=_daymetrics_index(rows,offset,job,heads,start,end)
    new=_daymetrics_new(folder,job,order,m,view,records,index)
    issues=_daymetrics_issues(rows[offset+1:],job,m,heads,start,end)
    check(before==_efficiency_stamp(folder),'指标复核期间批次变化，请重取快照')
    warnings=[]
    if start>=end:warnings.append('统计窗口与指令有效期无交集。')
    if not m.get('新件上限'):warnings.append('本令未批准新件，原清单不计新发现。')
    if attempts['缺证数']:warnings.append('有已登记尝试缺少可回放证据，保留在分母。')
    if set(attempts['排除原因'])-{'窗口或授权期外'}:warnings.append('有尝试无法归属本令，已排除，请核实本机栏目票与断点。')
    if new['未计入库原因']:warnings.append('有合格新件尚未核实当窗入库，请按原票逐件核对。')
    if new['排除原因'].get('隔离'):warnings.append('隔离发现不计合格新件，请复核原始材料。')
    if any(not v['分母'] for v in (new,attempts,issues)):warnings.append('分母为零的比率留空。')
    return dict(新件真实入库率=new,有效采集率=attempts,重复异常率=issues,质量提示=warnings)


def _daymetrics_selftest():
    _board_check(_daymetrics_rate(0,0,{})['比率'] is None and
                 _daymetrics_rate(1,3,{})['比率']==0.3333,'指标分母或精度错误')
    job=dict(任务号='示例',轮次='1',执行端='示例端')
    start=_board_deadline('2030-01-01T00:00:00+08:00')
    end=_board_deadline('2030-01-02T00:00:00+08:00')
    items=[dict(类别=k,环节='检索',代码='CLI_ERROR',位置='取号 发生20300101T00000%dZ'%n,
                事件号=str(n),摘要='虚构报错') for n,k in enumerate(('报错','报错','已恢复','审计提示'))]
    row=dict(类型='异常',任务号='示例',轮次='1',操作端='示例端',时间=start.isoformat(),
             数据=json.dumps(dict(持有记录='首轮',明细=items)))
    result=_daymetrics_issues([row,row],job,dict(检索组=[]),{'首轮'},start,end)
    _board_check((result['分子'],result['分母'])==(1,2),'异常去重或分组错误')
    return dict(离线通过=True,虚构演练=True,状态='离线通过')
