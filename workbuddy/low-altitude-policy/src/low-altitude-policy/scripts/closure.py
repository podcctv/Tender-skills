"""Read-only, command-scoped reconciliation. Never infer additions from table growth."""


def _closure_fetch(folder,m,nonce):
    """An HTTP success, a local filename or a draft alone cannot prove a download."""
    if not nonce:return '无工具凭据'
    check=_board_check
    check(re.fullmatch('[0-9a-f]{32}',nonce),'采集号异常')
    rel='evidence/fetch-'+nonce+'/'
    point=_newdoc_fetchmark(m,nonce)
    ok=point.with_suffix('.ok.json')
    root=folder/rel
    if not (root.exists() or point.exists() or ok.exists()):return '无工具凭据'
    request=read(_evidencecare_path(root/'请求.json'))
    result=read(_evidencecare_path(root/'结果.json'))
    check(read(_evidencecare_path(point))==request and
          read(_evidencecare_path(ok))==dict(凭据摘要=_fp([request,result])),'下载回执异常')
    if result['已取得原件'] is not True:return '取件未通过'
    response=result['下载核对']
    check(response['HTTP']==200 and result['原件路径']==rel+'main.pdf' and
          response['摘要']==result['摘要值'] and response['响应字节']==result['大小'],'下载字节异常')
    for name in ('main.pdf','response.bin'):
        data=file_facts(folder,rel+name)
        check((data['摘要值'],data['大小'])==(result['摘要值'],result['大小']),'下载原件变化')
    return '已取件'


def _closure_active(binding,job,order,m,seen):
    root,_=_collab_home(readonly=True)
    key=_fp(['栏目',job['地区']])
    lease=_cyclesearch_lease(root,_fp([binding['空间标识'],binding['根目录标识']]),key)
    if not lease:return
    slot=read(_evidencecare_path(root/('cycle-column-'+lease[0]+'.json')))
    if slot.get('指令号')!=order['记录号']:return
    identity=dict(归属=m['归属'],任务头=job['记录号'],指令号=order['记录号'],指令截止=_cycle_open(order,m,_board_time())[1],
                  本机轮=slot['本机轮'],范围号=m['范围号'],栏目区键=key)
    label=slot['编号']
    nonce=_fp([identity,lease[0],slot['快照号'],label,slot['子任务号']])[:32]
    _board_check(all(slot.get(k)==v for k,v in identity.items()) and
                 slot['持有摘要']==lease[0]==hashlib.sha256(slot['原运行号'].encode()).hexdigest() and
                 nonce==slot['采集号'] and label in m['起始次数'],'栏目凭据与指令不一致')
    if nonce not in seen:return dict(编号=label,采集号=nonce,记录号='')


def _closure_item(folder,binding,job,order,state,remote,rows,pin,cur):
    check=_board_check
    key=pin['摘要值']
    row=_intake_record(pin,state)
    pending=remote['未决'].get(key)
    held=_intake_hold(order,pin)
    if held or not _intake_match(pin,cur):
        return ('暂停对账' if row or pending else '隔离'),held or 'PDF_PIN_CHANGED'
    # Include historical versions and files in other roles. Reusing another policy's
    # receipt or an older row must never earn a new filing for this originating visit.
    related=[r for r in rows if r['类型']=='原件' and
             (r['结果']==pin['政策键'] or json.loads(r['数据'])['文件']['摘要值']==key)]
    if related!=([row] if row else []):return '暂停对账','INDEX_CONFLICT'
    hits=remote['按摘要'].get(key,[])
    if not row and not pending:
        screened,_=_intake_screen(folder,binding,[cur],remote)
        item=screened[0]
        if item['状态']!='待归档':return '隔离',item['代码']
        return '待归档','NEW_READY'
    ticket=read(_evidencecare_path(folder/'续查'/('上传断点-'+key+'.json')))['运行号']
    _unresolved_note(folder,binding,job,key,ticket)
    if not hits and pending=='sending' and not row:return '待独立回读','READBACK_PENDING'
    target=_archive_paths(binding['目标'],cur['原件'])[0]
    check(len(hits)==1 and hits[0]['远端路径']==target and hits[0]['大小']==pin['大小']
          and not hits[0].get('封装摘要') and hits[0]['已核'] is True,'实物冲突')
    if pending=='sending' and not row:return '待核销','SETTLE_PENDING'
    draft={k:v for k,v in cur['身份'].items() if k!='附件标识'}
    draft.update({k:hits[0][k] for k in ('文件标识','远端路径','大小','摘要值','已核')})
    _intake_receipt(binding,job,order,ticket,draft)
    check(read(_evidencecare_path(folder/'logs'/('solo-index-'+_fp(draft)+'.json')))==draft,'原始核销输出不符')
    if not row:
        check(pending=='done' and draft['文件标识'] in remote['未登记'],'原票与未登记项不符')
        return '已核销待登记','INDEX_PENDING'
    root,_=_collab_home(readonly=True)
    index=rows.index(row)
    check(not pending and index>rows.index(order) and row['任务号']==job['任务号']
          and row['轮次']==job['轮次'] and json.loads(row['数据'])['文件']==draft
          and remote['索引'][pin['政策键']]==dict(draft,历史=False) and _issue_owner_proof(root,binding,rows,index),
          '未确认本指令的唯一原件登记')
    if not _intake_marker(folder,order,pin,row):return '在册待复验','VERIFY_PENDING'
    return '闭环新增','CLOSED'


def _closure_report(folder,binding,job,order,m,state,remote,scan,rows):
    """Only committed visits after the signed baseline can produce a verified new item."""
    check=_board_check
    check(m['格式']=='cycle-2','仅适用含新件额度的连续采集指令')
    journal=read(_evidencecare_path(folder/'续查/任务进度.json'))['尝试记录']
    cases={d['尝试']['记录号']:d for d in m['新件']}
    notes={x['尝试记录号']:x for x in m['新件明细']}
    selected={x['版本号']:x for x in scan}
    visits=[];seen=set();ids=set()
    for label,start in m['起始次数'].items():
        history=journal.get(label,[])
        check(len(history)>=start,'签发时尝试基线回退')
        for item in history[start:]:
            rid=item['记录号']
            nonce=item.get('采集号')
            check(label==item['编号'] and rid not in ids and (not nonce or nonce not in seen)
                  and item.get('新件指令',order['记录号'])==order['记录号']
                  and digest({k:v for k,v in item.items() if k not in ('记录号','登记时间')})==rid,
                  '尝试凭据重复、变化或越界')
            visits.append(item);seen.add(nonce);ids.add(rid)
    check(set(notes)<=ids and set(cases)<=set(notes),'新件与尝试不一致')
    current=_closure_active(binding,job,order,m,seen)
    if current:visits.append(current)
    actions={
        '待取件':'仅按当前栏目票先 cycle lookup 查重，获准后取件',
        '已取待核':'逐页核正文、文号、发文机关和公开许可，再按本票 cycle record --discovery',
        '取件未通过':'如实登记受阻并释放栏目，禁止同票重复下载',
        '待归档':'先 cycle next --plan，按下一件申请 solo authorize，获准后仅发一次',
        '待独立回读':'按原票查真实节点并独立下载，禁止重传',
        '待核销':'比对独立下载件后按原票 solo settle，禁止重传',
        '已核销待登记':'先查在途包，未排队才用原始索引输入 auto queue --event index，按单写者流程确认',
        '在册待复验':'刷新整表和完整目录，按独立下载件 solo verify，禁止重复写表',
        '隔离':'保留原件，单件复核来源、身份和许可',
        '暂停对账':'保留原票，核对原件、实物、索引与独立回读凭据，禁止重传或补造',
        '闭环新增':'复用已登记件，禁止重传',
        '受阻':'按原异常退避补查，不得视为零结果'}
    details=[]
    for item in visits:
        rid=item['记录号']
        note=notes.get(rid,{})
        status=note.get('状态',item.get('结果','待取件'))
        code=note.get('代码','')
        fetched='凭据异常'
        try:
            fetched=_closure_fetch(folder,m,item.get('采集号'))
            if not rid:
                status={'已取件':'已取待核','取件未通过':'取件未通过'}.get(fetched,'待取件')
            if rid in cases:
                case=cases[rid]
                check(item==case['尝试'],'尝试已变化')
                pin=case['条目']['锁定']
                status,code=_closure_item(folder,binding,job,order,state,remote,rows,pin,selected.get(pin['版本号']))
        except (OSError,KeyError,ValueError,TypeError,IndexError,AttributeError,RuntimeError):
            status,code='暂停对账','PROOF_MISMATCH'
        details.append(dict(编号=item['编号'],尝试短号=rid[:12],版本号=note.get('版本号',''),
                            取件=fetched,状态=status,代码=code,计入新增=status=='闭环新增',
                            下一步=actions.get(status,'保留真实观察，按 cycle next 的调度继续')))
    count=Counter(x['状态'] for x in details)
    valid,until=_cycle_open(order,m,_board_time())
    action=next((actions[k] for k in ('暂停对账','待独立回读','待核销','已核销待登记','在册待复验',
                                     '已取待核','取件未通过','待取件','待归档') if count[k]),'按 cycle next 判断后续动作或收尾')
    if (remote['未决'] or remote['未登记']) and not any(count[k] for k in ('待独立回读','待核销','已核销待登记')):
        action=actions['暂停对账']
    return dict(状态='本指令新件只读复核',有效期内=valid,指令截止=until,尝试数=len(ids),栏目在途=bool(current),
                工具取件数=sum(x['取件']=='已取件' for x in details),合格新件数=len(cases),
                净新增入库数=count['闭环新增'],状态统计=dict(count),明细=details,
                下一步=action if valid else '指令已到期，保留原票，仅按当前权限对账，不得新取或新传',
                统计口径='本指令已登记尝试中的新件，须原票核销、独立回读、同轮索引确认及复验均一致。固定清单和历史复用不计',
                单写者流程='rowcheck locate，实测 A:R 18 格空且无公式，auto prepare 后只写无表头单行18格一次，重导全表并 auto confirm，再用带表头原差量 board verify --delta',
                允许执行=False,已发送=False)
