# Read-only checkpoint accounting. Identical work is a scheduling hint, never authority to skip evidence.
def _efficiency_parser(sub):
    p=sub.add_parser('efficiency',help='只读核对单轮产出、停滞与重复检索')
    modes=p.add_subparsers(dest='efficiency_cmd',required=True)
    modes.add_parser('selftest')
    modes.add_parser('demo').add_argument('--out',type=Path,required=True)
    review=modes.add_parser('review')
    review.add_argument('folder',type=Path)
    review.add_argument('--previous',type=Path)
    review.add_argument('--requests',type=Path)
    review.add_argument('--out',type=Path,required=True)


def _efficiency_name(key):
    # Restrict display to conventional local IDs. Never export a URL or arbitrary labels.
    name,_,label=key.partition(':')
    name=name if name in FIELDS else '待核'
    return name+':'+(label if re.fullmatch('(?:[A-Za-z]{1,5}[0-9]{1,7}|ID-[0-9a-f]{20})',label) else 'ID-'+digest(key))


def _efficiency_route(item):
    # Keep query, URL parameters, method, child column, date range and page distinct.
    return _fp([str(item.get(k,'')).strip() for k in
                ('网址','方法','实际检索词','子任务号','页码','起始','截止','请求指纹')])


def _efficiency_window(item):
    try:
        return bool(iso(item['起始']) and iso(item['截止']) and item['起始']<=item['截止'])
    except ValueError:
        return False


def _efficiency_requests(requests):
    """Propose reuse of one in-flight read only for exact, explicit, within-round duplicates."""
    _board_check(isinstance(requests,list) and len(requests)<=10000,'请按轮提供检索请求列表')
    first={}
    output=[]
    for n,item in enumerate(requests,1):
        _board_check(isinstance(item,dict) and present(item.get('编号')),'待查请求缺少编号')
        required=('网址','方法','实际检索词','子任务号','起始','截止','请求指纹')
        complete=(set(item)<=set(required)|{'编号','页码','要求复查','上次受阻'} and
                  all(present(item.get(k)) for k in required) and validurl(item['网址'])
                  and count(item.get('页码')) and item['页码']>0
                  and _efficiency_window(item)
                  and re.fullmatch('[a-f0-9]{64}',item['请求指纹']))
        repeat=0
        if complete and item.get('要求复查') is False and item.get('上次受阻') is False:
            repeat=first.setdefault((item['编号'],_efficiency_route(item)),n)
            if repeat==n:repeat=0
        output.append(dict(序号=n,编号=_efficiency_name(item['编号']),可共用首项=repeat or None,
                           动作='核对首项成功且证据未变后复用，否则独立执行' if repeat else '独立执行'))
    return dict(原请求数=len(output),可共用请求数=sum(bool(x['可共用首项']) for x in output),
                请求建议=output,允许跳过=False)


def _efficiency_journal(folder,scope,data,trusted):
    check=_board_check
    frozen,last=check_baseline(folder,scope)
    holder=folder/'续查'
    q=read(holder/'待办队列.json')
    alerts=read(holder/'异常记录.json')
    check(last and last.get('栏目基线')==frozen and all(
        o.get('快照号')==last.get('快照号') and o.get('范围号')==scope['范围号'] and o.get('格式')=='policy-1.2'
        for o in (q,alerts)),'断点快照不一致，先核实原批次')
    history=last['尝试记录']
    jobs=q['可执行']+q['受限待核']
    held={j['编号'] for j in q['受限待核']}
    check(len(held)==len(q['受限待核'])==last['受限待核数'] and len(q['可执行'])==last['可执行数']
          and len({j['编号'] for j in jobs})==len(jobs) and q['受限待核']==alerts['受限待核'],'待办或受限项不一致')
    omit={'尝试次数','断点','分栏断点','受阻子任务','可续子任务'}
    stripped=sorted([{k:v for k,v in j.items() if k not in omit} for j in jobs],key=lambda j:(j['优先级'],j['编号']))
    # Internal reuse is limited to the caller's validated checkpoint. CLI review always re-audits.
    if trusted is True:
        extras={'格式','快照号','下一动作','受限待核数','可执行数','栏目基线','尝试记录'}
        report={k:v for k,v in last.items() if k not in extras}
        report.update(提示=alerts['提示'],待办=stripped,待核栏目=alerts['待核栏目'])
    else:
        report=trusted if isinstance(trusted,dict) else audit(scope,data,folder)
    check(last['快照号']==digest([report,frozen,history]) and stripped==report['待办']
          and report['各表行数']=={name:len(data[name]) for name in FIELDS}
          and alerts['提示']==report['提示'] and alerts['待核栏目']==report['待核栏目'],
          '断点与核对结果不一致，保留原断点')
    seen={}
    for key,visits in history.items():
        ids=set()
        for item in visits:
            payload={k:v for k,v in item.items() if k not in ('登记时间','记录号')}
            check(key==item['编号'] and digest(payload)==item['记录号'] and item['记录号'] not in ids
                  and item['结果'] in ('受阻','无新增','进展') and re.fullmatch('[0-9a-f]{64}',item['摘要值']),
                  '尝试记录不完整或重复')
            ids.add(item['记录号'])
            if not trusted:
                # One path can legitimately represent different responses over time.
                check(_evidencecare_match(folder,item,cache=seen,scope=scope['范围号']),'尝试证据已变化')
    for job in jobs:
        items=history.get(job['编号'],[])
        check(len(items)==job['尝试次数'] and job.get('断点')==(items[-1] if items else None),'待办断点不符')
        if not trusted:
            replay={k:v for k,v in job.items() if k not in omit}
            check(_held_visits(folder,replay,items)==(job['编号'] in held)
                  and all(job.get(k)==replay.get(k) for k in ('分栏断点','受阻子任务','可续子任务')),
                  '受限状态或分栏断点不符')
    return report,history,held,frozen,last['快照号']


def _efficiency_visits(visits,job):
    routes=set()
    repeats=0
    previous=None
    marks=[]
    for v in visits:
        # Metadata-only edits to a note or retry reason never add evidence.
        token=(_efficiency_route(v),v['摘要值'],v['依据号'])
        repeats+=int(token in routes)
        routes.add(token)
        marks.append(_fp(v))
        previous=token
    current=[v for v in visits if v['依据号']==job.get('依据号')]
    stalled=False
    if len(current)>=2 and previous and previous[2]==job.get('依据号'):
        x,y=current[-2:]
        stalled=(x.get('子任务号')==y.get('子任务号') and
                 (x['摘要值']==y['摘要值'] or all(v['结果'] in ('受阻','无新增') for v in (x,y))))
    return dict(尝试轨迹=marks,重复检索次数=repeats,停滞=stalled,
                最近受阻=bool(current and current[-1]['结果']=='受阻'))


def _efficiency_stamp(folder):
    watched=('plan.json','results.json','栏目任务.json','续查/任务进度.json','续查/待办队列.json','续查/异常记录.json')
    for root in (folder,folder/'续查'):
        _board_check(root.is_dir() and not root.is_symlink() and not getattr(root.lstat(),'st_file_attributes',0)&0x400,
                     '批次缺断点、含链接或类型异常')
    def stamp(name):
        info=_guard_path(folder/name).lstat()
        return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
    return [stamp(name) for name in watched]


def _efficiency_snapshot(folder,area=None,*,trusted=False):
    """Extract a local checkpoint without serializing paths, queries, identity, evidence or URLs."""
    folder=Path(folder).absolute()
    stamps=_efficiency_stamp(folder)
    scope=read(folder/'plan.json')
    data=read(folder/'results.json')
    _board_check(data['范围号']==scope['范围号']==digest({k:v for k,v in scope.items() if k!='范围号'}),
                 '效率核对范围变化')
    report,history,held,frozen,marker=_efficiency_journal(folder,scope,data,trusted)
    tasks={t['任务号']:t for t in scope['地区与检索组']}
    _board_check(area is None or any(t['地区']==area for t in tasks.values()),'不在指定地区')
    logs_only=area is not None and any(t['地区']!=area for t in tasks.values())
    jobs={j['编号']:j for j in report['待办']}
    records={}
    for table,fields in FIELDS.items():
        for row in data[table]:
            ident=row.get(fields.split()[0])
            _board_check(present(ident) and table+':'+ident not in records,'主键为空或重复，不统计产出')
            records[table+':'+ident]=row
    columns=load_channels(folder,scope['范围号'],tasks)
    passed={}
    for sid,r in columns.items():
        if sid not in report['待核栏目'] and '检索日志:'+r['任务号'] in records:
            passed.setdefault('检索日志:'+r['任务号'],[]).append(_fp(sid))
    _board_check(sum(len(v) for v in passed.values())==report['分页记录通过数'],'栏目通过数不符')
    per={}
    evidence=set()
    for key in sorted(set(jobs)|set(history)|set(records)):
        table,_,ident=key.partition(':')
        job=jobs.get(key,{})
        if logs_only and table!='检索日志':continue
        if table=='检索日志' and area is not None and tasks.get(ident,{}).get('地区')!=area:continue
        row=records.get(key)
        label=_efficiency_name(key)
        _board_check(label not in per,'脱敏编号冲突')
        status='受限' if key in held else '待办' if job else '已核' if row else '未见'
        if table=='检索日志' and ident not in tasks:status='未见'
        if status=='已核' and table in ('文件版本','附件'):
            sha=row.get('摘要值','').lower()
            _board_check(re.fullmatch('[0-9a-f]{64}',sha),'证据缺少摘要')
            evidence.add(sha)
        group=tasks.get(ident,{}).get('检索组') if table=='检索日志' else None
        per[label]=dict(状态=status,检索组=group if group in _GROUP_SIGNALS else None,
                        优先级=job.get('优先级',9),未查=job.get('原状态')=='未查',
                        栏目=sorted(passed.get(key,[])),记录存在=row is not None,
                        **_efficiency_visits(history.get(key,[]),job))
    _board_check(stamps==_efficiency_stamp(folder),'效率核对期间批次已变化')
    result=dict(格式='efficiency-1',范围号=scope['范围号'],快照号=marker,仅本区检索日志=logs_only,
                批次指纹=_fp([os.path.normcase(str(folder.resolve())),area]),演练=data.get('演练') is True,
                核对口径='沿用本次断点，未另扫原件' if trusted else '静止副本重算审计与尝试证据',
                项目=per,原件指纹=sorted(evidence),证据数=len(evidence),
                可执行数=sum(x['状态']=='待办' for x in per.values()),
                受限待核数=sum(x['状态']=='受限' for x in per.values()),
                已留尝试数=sum(len(x['尝试轨迹']) for x in per.values()),
                停滞组数=sum(x['状态']=='待办' and x['停滞'] for x in per.values()),
                重复检索次数=sum(x['重复检索次数'] for x in per.values()))
    result['指纹']=_fp(result)
    return result


def _efficiency_validate(snapshot):
    _board_check(isinstance(snapshot,dict) and snapshot.get('格式')=='efficiency-1'
                 and snapshot.get('指纹')==_fp({k:v for k,v in snapshot.items() if k!='指纹'}),
                 '效率快照格式或摘要不符')
    for key,item in snapshot['项目'].items():
        kind,_,ident=key.partition(':')
        _board_check(kind in set(FIELDS)|{'待核'} and re.fullmatch(r'(?:[A-Za-z]{1,5}[0-9]{1,7}|ID-[0-9a-f]{20})',ident)
                     and item['状态'] in ('受限','待办','已核','未见'),'项目编号或状态异常')


def _efficiency_diff(before,after):
    _efficiency_validate(after)
    counts=dict.fromkeys(('已闭合数','重开数','新增证据数','原件减少数','新增尝试数','新增重复检索次数',
                          '有效推进组数','新增已核项数','未见数','新增通过栏目数','退回栏目数'),None)
    out=dict(基线可比=before is not None,演练=after['演练'],快照号=after['快照号'],仅本区检索日志=after['仅本区检索日志'],
             停滞组数=after['停滞组数'],逐组=[],**counts)
    if before is None:return out
    _efficiency_validate(before)
    _board_check(all(before[k]==after[k] for k in ('范围号','批次指纹','演练')),'禁止跨批次、跨地区或混合演练比较')
    out.update(dict.fromkeys(counts,0))
    out.update(前快照号=before['快照号'],
               新增证据数=len(set(after['原件指纹'])-set(before['原件指纹'])),
               原件减少数=len(set(before['原件指纹'])-set(after['原件指纹'])))
    open_states={'待办','受限'}
    for key in sorted(set(before['项目'])|set(after['项目'])):
        old=before['项目'].get(key,{})
        new=after['项目'].get(key,{})
        past,now=old.get('尝试轨迹',[]),new.get('尝试轨迹',[])
        n=len(now)-len(past)
        repeat=new.get('重复检索次数',0)-old.get('重复检索次数',0)
        _board_check(now[:len(past)]==past and 0<=repeat<=n,'尝试历史回退或改写，停止量化')
        a,b=old.get('状态','未见'),new.get('状态','未见')
        added=len(set(new.get('栏目',[]))-set(old.get('栏目',[])))
        lost=len(set(old.get('栏目',[]))-set(new.get('栏目',[])))
        closed=a in open_states and b=='已核'
        reopened=a=='已核' and b in open_states
        missing=(a!='未见' and b=='未见') or (old.get('记录存在') and not new.get('记录存在'))
        first=a=='未见' and b=='已核'
        advance=bool((closed or first or added) and not (lost or reopened or missing))
        out['新增通过栏目数']+=added
        out['退回栏目数']+=lost
        out['已闭合数']+=closed
        out['重开数']+=reopened
        out['新增已核项数']+=first
        out['有效推进组数']+=advance
        out['未见数']+=bool(missing)
        out['新增尝试数']+=n
        out['新增重复检索次数']+=repeat
        out['逐组'].append(dict(编号=key,前状态=a,状态=b,新增尝试数=n,新增重复检索次数=repeat,
                               新增通过栏目数=added,退回栏目数=lost,已闭合=closed,重开=reopened,
                               未见=bool(missing),有效推进=advance,停滞=b=='待办' and new['停滞']))
    if after['仅本区检索日志']:out.update(新增证据数=None,原件减少数=None)
    return out


def _efficiency_advice(snapshot,limit=8):
    _efficiency_validate(snapshot)
    def order(item):
        key,row=item
        return (len(row['尝试轨迹'])+int(row['停滞']),row['优先级'],key)
    hints=[]
    for key,j in sorted(snapshot['项目'].items(),key=order):
        if j['状态']!='待办':continue
        if j['最近受阻']:
            act,reason='核访问条件并复查，保留原受阻记录','最近受阻'
        elif j['停滞']:
            act,reason='换入口或核对缺漏子栏，保留原任务','连续同证据或连续受阻、无新增'
        elif j['未查']:
            act,reason='优先核对官方入口','尚未检索'
        elif key.startswith('检索日志:'):
            act,reason='沿断点补分页与候选去向','栏目或日志未闭合'
        else:
            act,reason='对照原待办复核证据','审计仍有缺口'
        hints.append(dict(编号=key,动作=act,原因=reason))
    return dict(建议顺序=[x['编号'] for x in hints],建议=hints[:limit],停滞组数=snapshot['停滞组数'],
                重复检索次数=snapshot['重复检索次数'],受限待核数=snapshot['受限待核数'],允许跳过=False)


def _efficiency_demo(folder):
    _gap_demo(folder)
    scope=read(folder/'plan.json')
    data=read(folder/'results.json')
    next_batch(folder,scope,data,audit(scope,data,folder))
    before=_efficiency_snapshot(folder)
    write(folder/'尝试.json',dict(范围号=scope['范围号'],记录=[
        dict(编号='检索日志:S0002',网址='https://example.org/probe',方法='站内检索',结果='进展',
             原因='虚构尝试'+str(i),下一步='补查',证据='V1.txt') for i in (1,2)]))
    (folder/'new.txt').write_text('演练附件，仅供测试。',encoding='utf-8')
    data['附件'][0].update(状态='已核',路径='new.txt',定位='第一行',链接='https://example.org/a',
                          可读性='可读',完整性='完整',摘要值=file_facts(folder,'new.txt')['摘要值'])
    (folder/'results.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    next_batch(folder,scope,data,audit(scope,data,folder),record='尝试.json')
    after=_efficiency_snapshot(folder)
    return before,after


def _efficiency_run(a):
    if a.efficiency_cmd=='selftest':
        with tempfile.TemporaryDirectory() as tmp:
            before,after=_efficiency_demo(Path(tmp)/'demo')
            changes=_efficiency_diff(before,after)
            _board_check(changes['已闭合数']==changes['新增证据数']==changes['有效推进组数']==1
                         and changes['停滞组数']==changes['新增重复检索次数']==1
                         and changes['新增尝试数']==2 and _efficiency_diff(after,after)['有效推进组数']==0,
                         '演练统计不符')
            return dict(状态='通过',演练=True,变动=changes,建议=_efficiency_advice(after))
    if a.efficiency_cmd=='demo':
        a.out.mkdir(parents=True,exist_ok=False)
        before,after=_efficiency_demo(a.out/'演练批次')
        write(a.out/'基线.json',before)
        req=dict(编号='检索日志:S0002',方法='站内',网址='https://example.org/p',实际检索词='演练',
                 子任务号='D1',起始='2025-01-01',截止='2026-01-01',页码=1,请求指纹=_fp('synthetic'),
                 要求复查=False,上次受阻=False)
        rows=[req,req,dict(req,要求复查=True),dict(req,页码=2)]
        write(a.out/'演练请求.json',rows)
        requests=_efficiency_requests(rows)
    else:
        _board_check(not a.out.resolve().is_relative_to(a.folder.resolve()),'请在批次外另建输出目录')
        before=read(_guard_path(a.previous)) if a.previous else None
        requests=_efficiency_requests(read(_guard_path(a.requests)) if a.requests else [])
        after=_efficiency_snapshot(a.folder)
    changes=_efficiency_diff(before,after)
    advice=_efficiency_advice(after)
    if a.efficiency_cmd!='demo':a.out.mkdir(parents=True,exist_ok=False)
    write(a.out/'效率快照.json',after)
    write(a.out/'逐组比较.json',changes)
    write(a.out/'续查建议.json',advice)
    write(a.out/'轮内请求.json',requests)
    return dict(演练=after['演练'],变动={k:v for k,v in changes.items() if k!='逐组'},
                证据数=after['证据数'],可执行数=after['可执行数'],受限待核数=after['受限待核数'],
                可共用请求数=requests['可共用请求数'],建议=advice['建议'],允许跳过=False)
