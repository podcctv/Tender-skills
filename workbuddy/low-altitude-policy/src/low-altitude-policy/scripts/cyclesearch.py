"""One cycle-authorized column visit, bound to a real local lease and fresh journal entry."""
_cyclesearch_origin=object()


def _cyclesearch_guard(con,binding,job,active,checkpoint,a):
    """Only an in-process call from the cycle dispatcher may operate a column lease."""
    _intake_binding(binding,job)
    _board_check(getattr(a,'cyclesearch',None) is _cyclesearch_origin and active and active['结果']=='连续采集'
                 and a.action in ('plan','take','confirm','release') and a.kind=='栏目'
                 and a.key==_fp(['栏目',job['地区']]) and a.head==job['记录号']
                 and a.command==active['记录号'] and not a.candidates
                 and (a.action=='release' or _board_time()<_board_deadline(a.cycle_end))
                 and Path(checkpoint['批次目录'])==a.folder and checkpoint.get('快照号')==a.marker,
                 '连续采集仅允许 cycle 操作当前栏目，须核对任务、指令与断点')
    _intake_live(con,binding,job,active,a.auto_run,a.phase=='take')


def _cyclesearch_lease(root,team,key):
    """Look up the existing team/area slot without extending it or disclosing its secret."""
    import time
    if not _guard_path(root/'leases.sqlite3').exists():return None
    row=_checkup_db(root,'leases.sqlite3',lambda db:db.execute(
        "SELECT owner,until FROM leases WHERE team=? AND kind='栏目' AND item=? AND phase='held'",
        (team,key)).fetchone())
    return row if row and row[1]>int(time.time()) else None


def _cyclesearch_feed(folder,a,slot,history):
    """Bind exactly one public observation to this ticket, not to a mutable local result row."""
    check=_board_check
    path=file_facts(folder,a.record)['路径']
    check(path.startswith('logs/') and path.lower().endswith('.json'),'请提供本批 logs 下的单次尝试 JSON')
    obj=read(folder/path)
    check(isinstance(obj,dict) and set(obj)=={'范围号','采集号','记录'} and obj['范围号']==slot['范围号']
          and obj['采集号']==slot['采集号'] and isinstance(obj['记录'],list) and len(obj['记录'])==1,
          '采集号或范围不符，每张栏目票仅可登记一项')
    entry=obj['记录'][0]
    fields='编号 子任务号 方法 结果 网址 原因 下一步 证据 HTTP状态 Retry-After 实际检索词 页码 起始 截止 请求指纹'.split()
    check(isinstance(entry,dict) and set(entry)<=set(fields) and entry.get('编号')==slot['编号']
          and entry.get('子任务号','')==slot['子任务号'] and entry.get('结果') in ('进展','无新增','受阻')
          and all(present(entry.get(k)) for k in ('原因','下一步','证据','方法','网址'))
          and validurl(entry['网址']) and urlsplit(entry['网址']).scheme=='https',
          '仅登记获准编号和子任务的真实公开 HTTPS 尝试，须有方法、结果、原因、下一步和新证据')
    if 'HTTP状态' in entry:
        status=entry['HTTP状态']
        check(type(status) is int and 100<=status<600 and (status<400 or entry['结果']=='受阻'),
              'HTTP 状态须为真实整数，失败响应应记录受阻')
    facts=file_facts(folder,entry['证据'])
    rel=facts['路径']
    check(rel.startswith('evidence/') and all(str(v['证据']).replace('\\','/').casefold()!=rel.casefold()
          for group in history.values() for v in group),'须在 evidence 下另存本次实测原件，不可复用历史尝试路径')
    # Freeze the validated input so an edited hand-off file cannot substitute another group.
    feed=dict(范围号=obj['范围号'],记录=[dict(entry,证据=rel,采集号=slot['采集号'])])
    return _solo_file(folder,'logs/cycle-observation-'+_fp(feed)+'.json',feed),facts


def _cyclesearch_commit(root,binding,job,order,folder,a,plan,data,slot,team,key):
    from contextlib import closing
    check=_board_check
    with closing(_auto_journal(root,None)) as con,con:
        _intake_live(con,binding,job,order,a.run)
        rows=board_read(a.sheet)
        check(_order_current(_board_state(rows,binding['表标识']),job)==order and
              _auto_observation(a.facts)['总表摘要']==hashlib.sha256(a.sheet.read_bytes()).hexdigest(),
              '登记前总表或指令发生变化')
        before=_efficiency_stamp(folder)
        check(_cyclesearch_stamp(folder)==slot['输入摘要'],'栏目取号后原批次已变化，禁止套用旧票')
        report,history,_,_,marker=_efficiency_journal(folder,plan,data,audit(plan,data,folder))
        check(marker==slot['快照号'],'栏目断点变化，须重新核对')
        rel,facts=_cyclesearch_feed(folder,a,slot,history)
        lease=_cyclesearch_lease(root,team,key)
        check(lease and lease[0]==slot['持有摘要'] and before==_efficiency_stamp(folder),
              '栏目票失效或批次变化，保留现场')
        _intake_live(con,binding,job,order,a.run)
        check(_board_time()<_board_deadline(slot['指令截止']),'指令已到期，保留原始凭据待复核')
        discovery={}
        if getattr(a,'discovery',None):
            rel,discovery=_newdoc_prepare(folder,root,binding,job,order,a,slot,rel,facts,history,rows,
                                          _board_state(rows,binding['表标识']))
            _intake_live(con,binding,job,order,a.run)
            check(before==_efficiency_stamp(folder) and _board_time()<_board_deadline(slot['指令截止']) and
                  _cyclesearch_lease(root,team,key)==lease,'核验期间授权、断点或栏目租约变化')
        updated=next_batch(folder,plan,data,report,record=rel)
        entry=read(folder/'续查/任务进度.json')['尝试记录'][slot['编号']][-1]
        check(entry['摘要值']==facts['摘要值'] and entry.get('采集号')==slot['采集号']
              and updated['快照号']!=marker,'实测证据或登记结果不符，须核实原始断点')
        saved=_checkpoint(con,binding,rows,job)
        check(saved['快照号']==updated['快照号'],'尝试留存后断点不一致，请先核验')
        return entry,updated['快照号'],discovery


def _cyclesearch_stamp(folder):
    return _fp([file_facts(folder,name)['摘要值'] for name in ('plan.json','results.json','栏目任务.json')])


def _cyclesearch_run(a,binding,job,order,folder,view):
    """A successful take is required for live retrieval or a new evidence entry."""
    check=_board_check
    check(a.action in ('take','record','release','lookup','scout','qualify') and order and order['结果']=='连续采集',
          '本轮没有连续采集授权')
    is_release=a.action=='release'
    label=view.get('下一编号','')
    child=view.get('下一子任务号','')
    check(is_release or (view.get('动作')=='采集' and re.fullmatch('检索日志:S[0-9]{4}',label)),
          '当前未轮到栏目采集，请按 cycle next 的下一步办理')
    root,_=_collab_home(readonly=True)
    team=_fp([binding['空间标识'],binding['根目录标识']])
    key=_fp(['栏目',job['地区']])
    local=_evidencecare_path(a.sheet)
    check(local.parent==folder/'logs','请把当次完整总表快照存入批次 logs')
    snapshot=file_facts(folder,a.snapshot.as_posix())['路径']
    check(snapshot.startswith('logs/'),'仅接受本批 logs 下的实时目录回读')
    plan=read(_guard_path(folder/'plan.json'))
    data=read(_guard_path(folder/'results.json'))
    check(not plan.get('演练') and not data.get('演练'),'禁止使用演练材料进行正式检索')
    marker=read(_guard_path(folder/'续查/任务进度.json'))['快照号']
    window=view['本轮调度']
    check(is_release or marker==window['检索调度'].get('快照号'),'调度后断点变化，先重新查阅下一项')
    identity=dict(归属=_intake_binding(binding,job),任务头=a.head,指令号=order['记录号'],指令截止=window['指令截止'],
                  本机轮=a.run,范围号=plan['范围号'],栏目区键=key)
    def call(action,ticket=None):
        args=argparse.Namespace(folder=folder,workspace=a.workspace,sheet=local.relative_to(folder).as_posix(),
            table_id=binding['表标识'],task=a.task,head=a.head,snapshot=snapshot,candidates=None,action=action,
            auto_run=a.run,run=ticket,key=key,kind='栏目',retirement=None,cyclesearch=_cyclesearch_origin,
            command=order['记录号'],marker=marker,phase=a.action,cycle_end=window['指令截止'])
        return collab_run(args,plan,data)
    base=dict(允许采集=False,允许上传=False,允许直接写表=False,总表已更改=False,允许提交=False,
              已登记=False,已释放=False,编号=label,子任务号=child,范围号=plan['范围号'])
    lease=_cyclesearch_lease(root,team,key)
    if a.action=='take':
        if lease:return dict(base,状态='栏目已占用，禁止重复采集',到期=lease[1])
        stamp=_cyclesearch_stamp(folder)
        assigned=call('plan')
        check(not assigned['未入索引'] and not assigned['上传恢复'] and any(
            group['栏目区键']==key and group['本机负责'] and label[5:] in group['任务号']
            for group in assigned['栏目分工']),'先核对未决上传、实物与栏目分工')
        ticket=assigned['运行号']
        grant=call('take',ticket)
        if grant['状态']!='获准':return dict(base,状态='栏目未获准，禁止重复采集')
        grant=call('confirm',ticket)
        check(grant['状态']=='获准' and stamp==_cyclesearch_stamp(folder),'栏目票失效或原批次变化')
        owner=hashlib.sha256(ticket.encode()).hexdigest()
        nonce=_fp([identity,owner,marker,label,child])[:32]
        slot=dict(**identity,持有摘要=owner,原运行号=ticket,采集号=nonce,编号=label,子任务号=child,
                  快照号=marker,输入摘要=stamp)
        _solo_file(root,'cycle-column-'+owner+'.json',slot)
        return dict(base,状态='已核准本次栏目采集',允许采集=True,来源主机=window['来源主机'],
                    新件剩余=window['新件上限']-window['新件已用'],采集号=nonce,到期=grant['到期'])
    if is_release and not lease:return dict(base,状态='本栏目无有效占用')
    check(lease,'缺少本轮有效栏目票，请先核实上次采集，禁止补造尝试')
    slot=read(_evidencecare_path(root/('cycle-column-'+lease[0]+'.json')))
    ticket=slot['原运行号']
    check(all(slot.get(k)==v for k,v in identity.items()) and slot['持有摘要']==lease[0]
          and hashlib.sha256(ticket.encode()).hexdigest()==lease[0]
          and slot['采集号']==_fp([identity,lease[0],slot['快照号'],slot['编号'],slot['子任务号']])[:32],
          '栏目标识、执行窗口或指令变化，保留旧轮占用直至自然到期')
    base.update(编号=slot['编号'],子任务号=slot['子任务号'])
    if not is_release:
        # Another group's backoff can expire while this response is in flight.
        check(marker==slot['快照号'] and any(
            (x['编号'],x['子任务号'],x['状态'])==(slot['编号'],slot['子任务号'],'可执行')
            for x in window['检索调度']['明细']),
              '当前可执行项或快照已变化，禁止跨号登记')
        check(call('confirm',ticket)['状态']=='获准','栏目租约无效，拒绝登记')
        if a.action in ('lookup','scout','qualify'):
            # Confirm can extend until across a second boundary. Read that same owner's new deadline.
            lease=_cyclesearch_lease(root,team,key)
            check(lease and lease[0]==slot['持有摘要'],'栏目授权已变更，禁止继续取件')
            rows=board_read(a.sheet)
            state=_board_state(rows,binding['表标识'])
            check(_order_current(state,job)==order and _cyclesearch_stamp(folder)==slot['输入摘要'],
                  '指令或本机输入有变化，请先对账')
            m=_intake_list(folder,binding,job,order)
            remote=_intake_remote(folder,a,binding,state,job,rows)
            if a.action in ('scout','qualify'):
                return {**base,**_city_run(a,folder,binding,job,order,rows,m,slot,lease,remote)}
            answer={**base,**_newdoc_lookup(folder,binding,job,m,slot,a.candidate,remote)}
            if getattr(a,'fetch_pdf',False) and answer['可核对主件']:
                answer.update(_acq_primary(a,folder,binding,job,order,rows,m,slot,lease))
            elif (_newdoc_fetchmark(m,slot['采集号']).exists() or
                  (folder/'evidence'/('fetch-'+slot['采集号'])).exists()):
                answer.update(可核对主件=False,状态='本票已有取数记录，核原请求和本地凭据，不再下载')
            return answer
        entry,marker,discovery=_cyclesearch_commit(root,binding,job,order,folder,a,plan,data,slot,team,key)
        base.update(discovery)
        base.update(已登记=True,尝试记录号=entry['记录号'],快照号=marker,结果=entry['结果'],
                    待审核入库=entry['结果']=='进展' and discovery.get('新件状态') not in ('已核待归档','复用'),已认定检索完成=False)
    result=call('release',ticket)
    check(result['状态']=='已释放','未核实栏目释放，请先查断点，禁止重采或重复登记')
    return dict(base,状态='已释放栏目' if is_release else '已留存尝试并释放栏目',已释放=True)
