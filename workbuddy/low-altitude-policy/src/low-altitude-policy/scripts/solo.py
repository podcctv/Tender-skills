"""Single-device intake and recovery. All network operations belong to WorkBuddy."""
def _solo_paused(state,job):
    return bool(state.get('指令')) and (_order_current(state,job) or {}).get('结果')=='暂停采集'


def _solo_parser(sub):
    modes=sub.add_parser('solo',help='单机负责人按本轮任务核对单件归档').add_subparsers(dest='step',required=True)
    for step in ('plan','authorize','settle','verify'):
        p=modes.add_parser(step,allow_abbrev=False)
        for name in ('workspace','sheet','facts','folder','snapshot'):p.add_argument('--'+name,type=Path,required=True)
        for name in ('task','head','run','version'):p.add_argument('--'+name,required=True)
        if step in ('authorize','settle'):p.add_argument('--ticket',required=True)
        if step in ('verify','settle'):p.add_argument('--download',required=True)

def _solo_attempts(folder):
    """Only a proven mismatch in historical search bytes can enter limited mode."""
    journal=folder/'续查'/'任务进度.json'
    if not _guard_path(journal).exists():return []
    log=read(journal)
    seen={}
    for key,items in log['尝试记录'].items():
        for item in items:
            if item.get('编号')!=key or not _evidencecare_match(folder,item,cache=seen,scope=log['范围号']):
                # A torn file, corrupted ledger, or an out-of-scope path must still fail closed.
                info=_evidencecare_attempts(folder)
                _board_check(info['缺口'] and all(d['代码'] in ('EVIDENCE_HASH','EVIDENCE_MISSING')
                    and re.fullmatch(r'检索日志:S[0-9]{4,}',d['编号']) for d in info['缺口']),
                    '断点结构、路径或留存件异常，停止并复核')
                return info['缺口']
    return []


def _solo_doc(folder,job,vid,gaps=()):
    check=_board_check
    results=read(_guard_path(folder/'results.json'))
    source=[v for v in results['文件版本'] if v.get('版本号')==vid]
    check(len(source)==1 and source[0].get('发文地区')==job['地区'] and
          re.fullmatch('V[0-9]{3}',vid or ''),'只可处理本任务地区唯一主件')
    item=source[0]
    check(item.get('状态') in ('现行有效','部分修改','有效','已届满','已废止') and
          item.get('公开归档') is True and present(item.get('原件定位')),'主件状态、证据定位或公开许可待核')
    rows=[o for o in team_candidates(folder,results)[0] if o['版本号']==vid and not o['附件号']]
    check(len(rows)==1 and rows[0]['文件名'].lower().endswith('.pdf'),'指定项不是独立合格的 PDF 主件')
    obj=rows[0]
    for other in results['文件版本']+results['附件']:
        if other is not item and str(other.get('摘要值','')).lower()==obj['摘要值']:
            check(other.get('公开归档') is True,'同摘要资料公开许可不一致，暂缓自动归档')
    if gaps:
        # Never reuse an affected path, even if the new bytes look like a valid PDF.
        bad={d['记录号'] for d in gaps}
        history=read(_guard_path(folder/'续查'/'任务进度.json'))['尝试记录']
        for visits in history.values():
            for v in visits:
                if v['记录号'] in bad:
                    check(v['证据'].replace(chr(92),'/').casefold()!=obj['路径'].casefold()
                          and v['摘要值']!=obj['摘要值'],'指定原件与缺证路径或内容有关联')
    identity={k:item.get(k) for k in ('发文地区','制发机关','标题','本件文号','原文链接')}
    identity.update(附件标识='')
    policy_key(identity)
    return obj,identity


def _solo_limit(binding,state,job,folder,command):
    gaps=_solo_attempts(folder)
    mode=command['结果'] if command else ''
    target=json.loads(command['数据'])['对象'] if command else ''
    result={}
    if mode in ('批量归档','连续采集'):
        if mode=='连续采集':result['连续采集']=True
        result.update(_intake_limits(binding,state,job,folder,command,gaps))
    if gaps:
        result.update(历史缺证=[{k:d[k] for k in ('编号','记录号','代码')} for d in gaps],
                      历史缺证数=len(gaps),允许提交=False,仅限指定操作=True)
        if binding['多人协作'] or binding['角色']!='负责人' or mode not in ('优先归档','指定补查','批量归档','连续采集'):
            return {**result,'阻塞':'历史缺证，先保全原件，由负责人明确单件指令'}
    if mode=='指定补查':
        scope=read(_guard_path(folder/'plan.json'))
        matches=[t for t in scope['地区与检索组'] if t['地区']==job['地区'] and t['任务号']==target]
        queue=read(_guard_path(folder/'续查'/'待办队列.json'))
        if not matches or not any(j['编号']=='检索日志:'+target for j in queue['可执行']):
            return {**result,'阻塞':'指定检索组不在本人当前可执行待办，禁止扩大范围或重复查'}
        result['先查编号']='检索日志:'+target
    if mode=='优先归档':
        result['先归档编号']=target
        if gaps:
            try:
                obj,identity=_solo_doc(folder,job,target,gaps)
                result['限定原件摘要']=obj['摘要值']
                result['限定政策键']=policy_key(identity)
            except (OSError,ValueError,TypeError,KeyError):
                return {**result,'阻塞':'指定主件未通过独立性或归档资格核验'}
    return result


def _solo_feedback(result,job):
    if result.get('批量归档'):yield from _intake_feedback(result,job)
    for d in result.get('历史缺证',[]):
        yield dict(事件号='gap-'+_fp([job['任务号'],job['轮次'],d['记录号']]),类别='异常',环节='断点',
                   代码='ATTEMPT_GAP',摘要='历史尝试无可匹配原件，未用于当前认定',
                   位置=d['编号'].replace(':',' ')+' '+d['记录号'][:10],
                   下一步='按原摘要查找候选，无法找回的另做补查，保留历史')


def _solo_next(state,result):
    """One next step. No action description is itself a write permit."""
    task=result.get('任务') or {}
    def step(name,obj=''):
        return dict(动作=name,对象=obj,仅为指引=True,允许直接写表=False,允许直接上传=False)
    if result.get('在途记录号'):return step('核实在途写入')
    if result.get('待投递或核对'):return step('先确认原业务包')
    if result.get('异常待投递'):return step('回读或投递原异常包')
    if not result.get('允许开工'):return step('按状态处理，禁止新采集')
    if not result.get('批次目录'):return step('核对本轮范围与原批次')
    if result.get('连续采集'):return step('执行 cycle next，逐件回读后再取下一步')
    if result.get('批量归档'):return step('按固定清单执行 intake next 并逐件复验')
    if result.get('先查编号'):return step('指定补查',result['先查编号'])
    if result.get('先归档编号'):return step('核对指定主件',result['先归档编号'])
    hints=result.get('资料入库',{}).get('待查重编号',[])
    if hints:return step('先查重合格原件',hints[0])
    return step('原范围续查，逐件反馈')


def _solo_file(folder,rel,obj):
    target=_guard_path(folder/rel)
    _evidencecare_path(target.parent,'dir')
    if target.exists():_board_check(read(target)==obj,'单件私有记录与原件冲突')
    else:write(target,obj)
    return rel


def _solo_ready(binding,folder,obj,pk,choice):
    """A prior successful retrieval can supply exactly this file, without granting another fetch."""
    check=_board_check
    if choice['处置'] not in ('补抓缺失','本机已取待归档'):return False
    if choice.get('文件标识') or choice['政策键']!=pk:return False
    team=_fp([binding['空间标识'],binding['根目录标识']])
    root,_=_collab_home(readonly=True)
    pending=_guard_path(root/('pending-'+team+'-'+pk+'.json'))
    if choice['处置']=='补抓缺失':
        check(not pending.exists(),'本机待归档记录有变化，重新核实')
        return True
    check(pending.is_file() and read(pending)==dict(格式='policy-1.2',范围号=team,
        摘要值=obj['摘要值'],原件=str(folder/obj['路径'])),'本机待归档来源、归属或摘要不符')
    proof=file_facts(folder,obj['路径'])
    check(proof['摘要值']==obj['摘要值'] and proof['大小']==obj['大小'],'原件已改变，暂停归档')
    return True


def _solo_run(a):
    """Derive a candidate and a receipt from one verified PDF. No remote writes."""
    check=_board_check
    binding=_auto_identity(a,inspect_only=True)
    check(binding['角色']=='负责人' and not binding['多人协作'] and not writer_pending(binding),
          '单件试运行限无在途写入的原负责人单机')
    folder=_evidencecare_path(a.folder,'dir')
    _batch_path(a.workspace,folder)
    _evidencecare_path(folder/'logs','dir')
    table=binding['表标识']
    local=_evidencecare_path(a.sheet)
    check(local.parent==folder/'logs','请把当次完整总表快照存入批次 logs')
    rows=board_read(local)
    check(hashlib.sha256(local.read_bytes()).hexdigest()==_auto_observation(a.facts)['总表摘要'],'总表回读已变化')
    state=_board_state(rows,table)
    job=_board_current(state,binding['节点'],a.task,a.head)
    order=_order_current(state,job)
    check(not _solo_paused(state,job),'总表已暂停，禁止启动单件试验')
    if order and order['结果'] in ('优先归档','指定补查'):
        check(order['结果']=='优先归档' and json.loads(order['数据'])['对象']==a.version,'与本轮指定操作不一致')
    limits=_solo_limit(binding,state,job,folder,order)
    check(not limits.get('阻塞'),'请先核实历史证据和负责人指令')
    batch=bool(limits.get('批量归档'))
    if batch:obj,identity,pin=_intake_gate(a,folder,binding,job,order,rows,state)
    else:obj,identity=_solo_doc(folder,job,a.version,limits.get('历史缺证',()))
    pk=policy_key(identity)
    key=obj['摘要值']
    target=_archive_paths(binding['目标'],obj)[0]
    plan=read(_guard_path(folder/'plan.json'))
    data=read(_guard_path(folder/'results.json'))
    if batch:
        supplement=_newdoc_rows(_intake_list(folder,binding,job,order))
        data['文件版本']=data['文件版本']+supplement
    check(not plan.get('演练') and not data.get('演练'),'演练材料不得进入正式归档')
    rel='logs/solo-source-'+_fp([identity,key,plan['范围号']])+'.json'
    snap_path=file_facts(folder,a.snapshot.as_posix())['路径']
    check(snap_path.startswith('logs/'),'只接受本批 logs 下的本轮目录回读')
    def collab(action,run=None):
        params=argparse.Namespace(folder=folder,workspace=a.workspace,sheet=local.relative_to(folder).as_posix(),
            table_id=table,task=a.task,head=a.head,snapshot=snap_path,candidates=rel,action=action,
            auto_run=a.run,run=run,key=key,kind='上传',retirement=None,solo=True,batch_version=a.version)
        return collab_run(params,plan,data)
    _solo_file(folder,rel,dict(范围号=plan['范围号'],候选=[identity]))
    def inspect():
        result=collab('plan')
        check(len(result['判断'])==1 and result['判断'][0]['政策键']==pk,'未得唯一正式查重判断')
        return result
    def confirmed(result):
        row=state['索引头'].get(pk)
        if not row:return None
        doc=json.loads(row['数据'])['文件']
        if doc.get('摘要值')!=key:return None
        check(all(doc.get(k)==v for k,v in identity.items() if k!='附件标识') and not doc.get('附件标识')
              and doc['大小']==obj['大小'],'同摘要身份或大小冲突')
        return row
    base=dict(版本号=a.version,摘要值=key,大小=obj['大小'],允许上传=False,允许直接写表=False,
              总表已更改=False,历史缺证数=limits.get('历史缺证数',0),整批验收=False)
    if a.step in ('settle','verify'):
        proof=_readback_log(folder,a.download)
        check(proof['摘要值']==key and proof['大小']==obj['大小'],'独立下载与主件不符，保留原票禁止重发')
        snap=read(_guard_path(folder/snap_path))
        hits=[d for d in snap['远端文件'] if d.get('摘要值')==key and d.get('远端路径')==target]
        check(len(hits)==1 and hits[0].get('已核') is True and hits[0].get('大小')==obj['大小']
              and hits[0].get('节点类型')!='网页','远端主件、路径或实物不唯一')
    if a.step in ('plan','verify'):
        result=inspect()
        row=confirmed(result)
        pending=len({d['上传键'] for d in result['上传恢复']})+result['其他未决数']
        base.update(查重结论=result['判断'][0]['处置'],实物回读数=result['实物回读数'],索引数=result['团队当前索引数'],
                    未入索引数=len(result['未入索引']),待恢复数=pending)
        if a.step=='verify':
            check(row and json.loads(row['数据'])['文件']['文件标识']==hits[0]['文件标识']
                  and not result['未入索引'] and not pending,'原件登记或目录对账未闭合，禁止重传')
            if batch:
                root,_=_collab_home(readonly=True)
                check(_issue_owner_proof(root,binding,rows,rows.index(row)),'尚未确认本机写入的整表前缀与原件行')
                _intake_marker(folder,order,pin,row,confirm=True)
            return dict(base,状态='指定主件已在册且独立回读一致',记录号=row['记录号'],可计本轮新增=False)
        if row:return dict(base,状态='已有同版索引，先复用并核对实物')
        if result['未入索引'] or pending:
            retry=[x for x in result['上传恢复'] if x['上传键']==key and x['状态'] in ('可核销','已核待登记')]
            return dict(base,状态='先对账，禁止重传',原运行号=retry[0]['原运行号'] if len(retry)==pending==1 else None)
        if not _solo_ready(binding,folder,obj,pk,result['判断'][0]):
            return dict(base,状态='非缺失主件，保留原处置并转核验')
        saved=dict(政策键=pk,摘要值=key,处置=base['查重结论'],任务头=a.head,任务号=a.task,本机轮=a.run,
                   负责人指令=(order or {}).get('记录号',''),总表指纹=_fp(rows),目录快照=file_facts(folder,snap_path)['摘要值'])
        _solo_file(folder,'logs/solo-plan-'+result['运行号']+'.json',saved)
        return dict(base,状态='待申请单件许可',查重运行号=result['运行号'],远端路径=target)
    check(re.fullmatch('[0-9a-f]{32}',a.ticket),'缺本件真实查重运行号')
    if a.step=='authorize':
        prior=read(_guard_path(folder/'logs'/('solo-plan-'+a.ticket+'.json')))
        journal=read(_guard_path(folder/'续查'/'团队查重.json'))
        check(prior==dict(政策键=pk,摘要值=key,处置=journal['判断'][0]['处置'],任务头=a.head,任务号=a.task,本机轮=a.run,
                  负责人指令=(order or {}).get('记录号',''),总表指纹=_fp(rows),目录快照=file_facts(folder,snap_path)['摘要值']),
              '查重后输入变化，先重新查重')
        check(journal['运行号']==a.ticket and journal['未入索引']==[] and journal['上传恢复']==[] and
              _solo_ready(binding,folder,obj,pk,journal['判断'][0]) and not confirmed(journal),'计划已消耗或有未决项，先重读实物')
        relfile='续查/待上传/'+obj['相对目录']+'/'+obj['文件名']
        _solo_stage_pdf(folder,obj,relfile)
        result=collab('upload',a.ticket)
        return {**base,**result,'说明':'仅允许上传为真时由客户端发送本件一次，按票回读，禁止重传'}
    check(a.step=='settle','未知单件动作')
    _unresolved_note(folder,binding,job,key,a.ticket)
    result=collab('settle',a.ticket)
    check(result.get('状态')=='已核' and result['回执']['文件标识']==hits[0]['文件标识'],'未核销，仅可按原票查证')
    draft={**result['索引草稿'],**result['回执']}
    check(draft['摘要值']==key and draft['远端路径']==target and policy_key(draft)==pk,'索引凭据不符')
    if batch:_intake_receipt(binding,job,order,a.ticket,draft,install=True)
    _solo_file(folder,'logs/solo-verified-'+_fp([job['记录号'],draft])+'.json',
               dict(原运行号=a.ticket,原件=draft,任务头=job['记录号'],**({'批量指令':order['记录号']} if batch else {})))
    rel=_solo_file(folder,'logs/solo-index-'+_fp(draft)+'.json',draft)
    return dict(base,状态='回执已核，待索引回读',索引输入=str(folder/rel),文件标识=draft['文件标识'])


def _solo_stage_pdf(folder,obj,relative):
    dest=folder/relative
    cur=folder
    for part in dest.parent.relative_to(folder).parts:
        _board_check(part not in ('','.','..'),'暂存路径非法')
        cur=cur/part
        cur.mkdir(exist_ok=True)
        _evidencecare_path(cur,'dir')
    src=_evidencecare_path(folder/obj['路径'])
    if not _guard_path(dest).exists():
        with src.open('rb') as source,dest.open('xb') as output:shutil.copyfileobj(source,output)
    _board_check(file_facts(folder,relative)['摘要值']==obj['摘要值'],'待上传副本内容不一致，禁止覆盖')


def _solo_guard(con,binding,job,rows,checkpoint,a):
    """Re-check even when a prior tool result claimed the run was ready."""
    state=_board_state(rows,binding['表标识'])
    active=_order_current(state,job)
    if active and active['结果'] in ('批量归档','连续采集'):
        if active['结果']=='连续采集' and (getattr(a,'cyclesearch',False) or a.action in ('take','confirm','release')):
            return _cyclesearch_guard(con,binding,job,active,checkpoint,a)
        if a.action=='plan' and not getattr(a,'solo',False):return
        _board_check(getattr(a,'solo',False) and a.action in ('plan','upload','settle'),
                     '批量指令仅接受依序核准的单件操作')
        _intake_live(con,binding,job,active,a.auto_run,a.action=='upload')
        manifest=_intake_list(Path(checkpoint['批次目录']),binding,job,active)
        if a.action=='upload' and active['结果']=='连续采集':
            if '试点' in manifest:
                _board_check(not _pilot_restricted(con,active,a.auto_run),'当前只允许核对原票')
            now=_board_time()
            ok,end=_cycle_open(active,manifest,now)
            _board_check(ok and (_board_deadline(end)-now).total_seconds()>120,'归档指令剩余时间不足')
        _board_check(any(p['版本号']==a.batch_version and p['摘要值']==a.key for p in manifest['清单']),
                     '不在本轮批量指令内')
        return
    if getattr(a,'action',None) in ('plan','settle','release','done'):return
    check=_board_check
    check(not _solo_paused(state,job),'负责人已暂停')
    if active:
        check(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='order_seen'").fetchone()
              and con.execute('SELECT head,command FROM order_seen WHERE scope=? AND lease=?',
                  (_auto_scope(binding),a.auto_run)).fetchone()==(job['记录号'],active['记录号']),
              '执行指令变化，请先 resume 重新核对')
    limits=_solo_limit(binding,state,job,Path(checkpoint['批次目录']),active)
    check(not limits.get('阻塞'),'历史证据或指令待核，禁止继续')
    if not limits.get('仅限指定操作'):return
    if limits.get('先归档编号'):
        check(a.action=='upload' and getattr(a,'solo',False) and a.key==limits['限定原件摘要'],
              '受限轮只允许 solo 核验指定独立 PDF')
    else:
        # The existing column lease covers an area. Require the assigned group in that very area.
        groups=read(_guard_path(Path(checkpoint['批次目录'])/'plan.json'))['地区与检索组']
        keys={_fp(['栏目',t['地区']]) for t in groups if t['地区']==job['地区']
              and '检索日志:'+t['任务号']==limits['先查编号']}
        check(a.action in ('take','confirm') and a.kind=='栏目' and a.key in keys,
              '受限补查只允许核对指定检索组，不得另取原件上传许可')


def _solo_index_proof(folder,job,a,limits):
    check=_board_check
    check(a.event=='index' and limits.get('先归档编号') and a.data,'受限轮不得提交验收或扩展归档')
    obj,identity=_solo_doc(folder,job,limits['先归档编号'],limits['历史缺证'])
    doc=read(_guard_path(a.data))
    check(doc.get('摘要值')==obj['摘要值'] and doc.get('大小')==obj['大小'] and
          policy_key(doc)==policy_key(identity) and doc.get('已核') is True and
          a.data==folder/'logs'/('solo-index-'+_fp(doc)+'.json'),'受限索引必须来自指定主件的核销输入')
    note=read(_guard_path(folder/'续查'/('上传断点-'+obj['摘要值']+'.json')))
    proof=read(_guard_path(folder/'logs'/('solo-verified-'+_fp([job['记录号'],doc])+'.json')))
    check(proof==dict(原运行号=note['运行号'],原件=doc,任务头=job['记录号']),'指定主件尚未完成回执核销')
