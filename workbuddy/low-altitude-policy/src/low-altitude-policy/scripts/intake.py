"""One frozen approval, one PDF at a time. No network I/O in this module."""


def _intake_parser(sub):
    commands=sub.add_parser('intake',help='负责人单机批量归档，逐件授权和回读').add_subparsers(dest='action',required=True)
    for mode in ('preview','stage','next','report','selftest'):
        p=commands.add_parser(mode,allow_abbrev=False)
        if mode=='selftest':continue
        for k in ('workspace','sheet','facts','folder','snapshot'):
            p.add_argument('--'+k,type=Path,required=True)
        p.add_argument('--task',required=True)
        p.add_argument('--head',required=True)
        if mode in ('preview','stage'):
            p.add_argument('--version',action='append',default=[])
            p.add_argument('--limit',type=int,default=5)
        if mode=='stage':
            p.add_argument('--human',action='store_true',required=True)
            p.add_argument('--out',type=Path,required=True)
            p.add_argument('--expect',help='锁定预览清单号')
        if mode=='next':
            p.add_argument('--run',required=True)
            p.add_argument('--plan',action='store_true',help='候选明确时一并生成该件的本机计划，不签发上传许可')


def _intake_binding(binding,job):
    _board_check(binding['角色']=='负责人' and not binding.get('多人协作')
                 and not binding.get('收件目录标识') and job and job['执行端']==binding['成员名']
                 and job['状态']=='执行中' and job['地区']!='统筹','仅原负责人单机处理本人执行中的地区任务')
    return _fp([_auto_scope(binding),job['任务号'],job['轮次'],job['地区'],job['执行端']])


def _intake_folder(con,binding,job):
    slot=_fp([_auto_scope(binding),job['任务号'],job['轮次']])
    prior=con.execute('SELECT path,scope FROM checkpoints WHERE slot=?',(slot,)).fetchone()
    _board_check(prior,'须先登记原批次断点')
    folder=Path(prior[0])
    _batch_path(Path(binding['工作空间']),folder)
    _board_check(_evidencecare_scope(folder)==prior[1],'批次范围已变更')
    return folder


def _intake_live(con,binding,job,command,run,reserve=False):
    scope=_auto_scope(binding)
    now=_board_time().timestamp()
    live=con.execute('SELECT lease,until_at FROM runs WHERE scope=?',(scope,)).fetchone()
    grant=con.execute('SELECT lease,head FROM grants WHERE scope=?',(scope,)).fetchone()
    _board_check(live and live[0]==run and grant==(run,job['记录号']) and not _auto_pending(con,scope)
                 and con.execute("SELECT 1 FROM sqlite_master WHERE name='order_seen'").fetchone()
                 and con.execute('SELECT head,command FROM order_seen WHERE scope=? AND lease=?',(scope,run)).fetchone()
                    ==(job['记录号'],command['记录号']),'批量指令、执行授权或待回读状态有变化，请先 resume')
    left=min(end for end in (live[1],_board_deadline(job['期限']).timestamp(),
             _ops_limit(con,scope,run),_segment_end(con,scope,run,job['记录号'])) if end is not None)-now
    _board_check(left>(120 if reserve else 0),'本轮余时不足，请保留原票并先核对执行窗口')
    return int(left)


def _intake_pin(item):
    obj=item['原件']
    return dict(版本号=item['版本号'],政策键=item['政策键'],摘要值=obj['摘要值'],大小=obj['大小'],
                依据摘要=item['依据摘要'],身份摘要=_fp([item['身份'],obj['相对目录'],obj['文件名'],obj['路径']]))


def _intake_list(folder,binding,job,command):
    check=_board_check
    target=json.loads(command['数据'])['对象']
    ids,seal=target.split('@')
    check(re.fullmatch('[a-f0-9]{64}',seal),'清单号不正确')
    path=_evidencecare_path(folder/'logs'/('intake-'+seal+'.json'))
    manifest=read(path)
    if command['结果']=='连续采集':
        check(_fp(manifest)==seal and manifest['归属']==_intake_binding(binding,job)
              and manifest['范围号']==_evidencecare_scope(folder)
              and manifest['任务头']==json.loads(command['数据'])['任务头'],'连续采集清单与原批准不符')
        _cycle_validate(manifest,ids)
        if manifest['格式']=='cycle-2':return _newdoc_expand(folder,job,command,manifest,seal)
        return manifest
    check(_fp(manifest)==seal and manifest['格式']=='archive-1' and
          manifest['归属']==_intake_binding(binding,job) and manifest['范围号']==_evidencecare_scope(folder)
          and manifest['任务头']==json.loads(command['数据'])['任务头']
          and ids.split(',')==[i['版本号'] for i in manifest['清单']],'批量授权清单、范围或内容有变化')
    return manifest


def _intake_marker(folder,command,pin,row,*,confirm=False):
    """A file in the remote tree, an index proposal or even an appended row is not final verification."""
    rec=dict(指令号=command['记录号'],原件登记=row['记录号'],核对摘要=_fp([row,pin]))
    rel='logs/intake-ok-'+_fp(rec)+'.json'
    root,_=_collab_home(readonly=True)
    private=Path(rel).name
    if confirm:
        _solo_file(root,private,rec)
        _solo_file(folder,rel,rec)
    pair=(_guard_path(root/private),_guard_path(folder/rel))
    for path in pair:
        if not path.exists():return False
        _board_check(read(path)==rec,'归档复核凭据损坏，须重新对账')
    return True


def _intake_hold(command,pin,code=''):
    # A restored source must not jump ahead of another item already in flight.
    root,_=_collab_home(readonly=True)
    identity=_fp([command['记录号'],pin])
    name='intake-hold-'+identity+'.json'
    path=_guard_path(root/name)
    if not path.exists():
        if not code:return ''
        _solo_file(root,name,dict(核对摘要=identity,代码=code))
    obj=read(path)
    _board_check(obj['核对摘要']==identity and obj['代码'] in
        ('PDF_PIN_CHANGED','PDF_REVISION','PDF_REMOTE','PDF_SOURCE'),'隔离记录异常，先对账')
    return obj['代码']


def _intake_record(pin,state):
    row=state['索引头'].get(pin['政策键'])
    if row:
        doc=json.loads(row['数据'])['文件']
        if (doc['摘要值'],doc['大小'])==(pin['摘要值'],pin['大小']):return row
    return None


def _intake_issues(rows):
    return [dict(版本号=x['版本号'],代码=x['代码'],原因=x['原因']) for x in rows if x['状态']=='隔离']


def _intake_match(pin,current):
    return current and current['状态']=='合格' and _intake_pin(current)==pin


def _intake_limits(binding,state,job,folder,command,gaps):
    manifest=_intake_list(folder,binding,job,command)
    selected=manifest['清单']
    scan={x['版本号']:x for x in _newdoc_scan(folder,job,gaps,manifest,only=[p['版本号'] for p in selected])}
    pending=[]
    isolated=list(manifest['隔离'])
    for pin in selected:
        vid=pin['版本号']
        row=_intake_record(pin,state)
        if row and _intake_marker(folder,command,pin,row):continue
        cur=scan.get(vid)
        held=_intake_hold(command,pin)
        if held or not _intake_match(pin,cur):
            sent=row or _unresolved_locator(folder,pin['摘要值'],binding)
            if sent:
                isolated.append(dict(版本号=vid,代码='PDF_SENT_CHANGED',原因='发送后材料或许可变化，暂停后续发送并核实原票'))
            else:
                isolated.append(dict(版本号=vid,代码=held or 'PDF_PIN_CHANGED',原因='签发后材料或许可有变，已隔离，请另核'))
                continue
        pending.append(vid)
    return dict(批量归档=True,仅限指定操作=True,允许提交=False,批准版本=[i['版本号'] for i in selected],
                待逐件核对=pending,归档隔离=isolated,清单号=manifest.get('原清单号') or _fp(manifest))


def _intake_feedback(result,job):
    for d in result.get('归档隔离',[]):
        yield dict(事件号='pdf-'+_fp([job['任务号'],job['轮次'],result['清单号'],d['版本号'],d['代码']]),
                   类别='异常',环节='归档',代码=d['代码'],位置=d['版本号'] or '主件台账',摘要=d['原因'],
                   下一步='复核本组原始详情、独立原件和核验记录' if d['代码'].startswith('NEW_') else
                        '核对主件与许可，修复后由负责人另行指定，禁止覆盖历史')


def _unresolved_released(folder,root,team,key,run,proof=None):
    """Remember an explicit, verified reopen. Never infer release from an absent lease."""
    path=_guard_path(folder/'续查'/('上传断点-'+key+'.json'))
    ticket=_guard_path(root/('ticket-'+_fp([team,'上传',key,run])+'.json'))
    if not path.is_file() or not ticket.is_file():return False
    note=read(path)
    if (note.get('团队摘要'),note.get('摘要值'),note.get('运行号'))!=(team,key,run):return False
    # A later grant can re-use the same locator. Its new private ticket invalidates this proof.
    name='released-upload-'+_fp([team,key,run,_fp(read(ticket))])+'.json'
    if proof is not None:
        _solo_file(root,name,dict(格式='upload-release-1',断点摘要=_fp(note),目录摘要=proof))
    saved=_guard_path(root/name)
    if not saved.is_file():return False
    memo=read(saved)
    return (memo.get('格式')=='upload-release-1' and memo.get('断点摘要')==_fp(note)
            and bool(re.fullmatch('[0-9a-f]{64}',memo.get('目录摘要',''))))


def _unresolved_locator(folder,key,binding=None):
    """An explicitly released ticket does not count as a send in a newly approved cycle."""
    path=_guard_path(folder/'续查'/('上传断点-'+key+'.json'))
    if path.exists():
        note=read(path)
        root,_=_collab_home(readonly=True)
        return not _unresolved_released(folder,root,note['团队摘要'],key,note['运行号'])
    # A lost workspace note cannot downgrade a transfer into a pre-send isolation.
    if binding:
        root,_=_collab_home(readonly=True)
        team=_fp([binding['空间标识'],binding['根目录标识']])
        if _guard_path(root/'leases.sqlite3').exists():
            query="SELECT 1 FROM leases WHERE team=? AND kind='上传' AND item=? AND phase IN ('sending','done')"
            return bool(_checkup_db(root,'leases.sqlite3',lambda db:db.execute(query,(team,key)).fetchone()))
    return False


def _unresolved_uploads(folder,root,team,records,known,by_sha,*,diagnose=False):
    """Use all local transfer leases for this team, not just today's authorized candidates."""
    indexed={r['文件标识'] for r in records}
    # Include tickets for a source which has subsequently disappeared or lost its permission.
    settled={d[k] for d in records for k in ('摘要值','封装摘要') if d.get(k)}
    outstanding={}
    if _guard_path(root/'leases.sqlite3').exists():
        query="SELECT item,phase FROM leases WHERE team=? AND kind='上传' AND phase IN ('sending','done')"
        for sha,phase in _checkup_db(root,'leases.sqlite3',lambda db:db.execute(query,(team,)).fetchall()):
            if phase=='done' and sha in settled:continue
            if sha in settled and (sha in known or any(i.get('封装摘要') and i['文件标识'] in indexed for i in by_sha.get(sha,[]))):continue
            outstanding[sha]=phase
    try:staging=_evidencecare_path(folder/'续查','dir')
    except FileNotFoundError:
        # A newly imported batch may have no local checkpoints, but team leases still apply.
        _evidencecare_path(folder,'dir')
        return outstanding
    for note_path in staging.glob('上传断点-*.json'):
        try:
            note=read(_guard_path(note_path))
            if note['团队摘要']!=team:continue
            sha=note['摘要值']
            _board_check(note_path.name=='上传断点-'+sha+'.json' and (sha in outstanding or sha in settled
                         or _unresolved_released(folder,root,team,sha,note['运行号'])),
                         '本机有未核对的发送断点，保留原票并暂停整批')
        except (ValueError,OSError,KeyError,TypeError,AttributeError):
            if not diagnose:raise
            # A read-only plan may report an orphan, but a failed proof must never imply zero.
            outstanding['orphan-'+_fp(note_path.name)]='凭证待核'
    return outstanding


def _unresolved_guard(folder,root,team,records,known,by_sha,key,source,*,independent=False):
    """Block a second upload even after a change of order, permission or visible material."""
    for sha,phase in _unresolved_uploads(folder,root,team,records,known,by_sha).items():
        if sha==key:continue  # The same lease can only answer pending/done, never grant twice.
        # An independently identified and isolated legacy conversion has a known outcome.
        # Its own replacement ZIP remains eligible. A role change also pins the exact PDF.
        if phase=='sending' and sha in known:
            role=known[sha].get('角色映射',{})
            if source==sha and key!=source:continue
            if independent and key==source and (not role or key==role.get('正文摘要')):continue
        raise ValueError('另有未决上传，先按原票核对实物及索引，禁止新增发送')


def _unresolved_note(folder,binding,job,key,run):
    """A filename or a remembered transfer ID alone is not an authoritative local locator."""
    team=_fp([binding['空间标识'],binding['根目录标识']])
    base=dict(格式='policy-1.2',范围号=_evidencecare_scope(folder),节点=binding['节点'],
              任务号=job['任务号'],目标=binding['目标'])
    _evidencecare_path(folder/'续查','dir')
    path,expected=_upload_note(folder,base,team,key,run)
    _board_check(path.is_file() and read(path)==expected,'原上传断点缺失或与本件原票不符，暂停核销')


def _intake_remote(folder,a,binding,state,job,rows):
    """Require the same full team snapshot used for a solo operation. Never trust an imported index."""
    snap_rel=a.snapshot.as_posix()
    check=_board_check
    check(snap_rel.startswith('logs/') and a.sheet.parent==folder/'logs','完整总表和团队回读必须来自原批次 logs')
    raw=read(folder/file_facts(folder,snap_rel)['路径'])
    check(raw.get('总表摘要')==file_facts(folder,'logs/'+a.sheet.name)['摘要值']==_auto_observation(a.facts)['总表摘要']
          and raw.get('表标识')==binding['表标识'] and board_read(a.sheet)==rows
          and not set(raw).intersection(('分工','索引','分工表数','索引完整')),'表标识、摘要或目录回读不符')
    check(len({i['文件标识'] for i in raw['远端文件']})==len(raw['远端文件']),'远端节点标识重复')
    files,by_sha,paths,index,unknown,proof=_team_readback(folder,snap_rel,binding,{**raw,'索引':state['索引']})
    root,_=_collab_home(readonly=True)
    team=_fp([binding['空间标识'],binding['根目录标识']])
    known=_known_webs(root,team,files,state['索引'])
    unknown=set(unknown)-{r['文件标识'] for r in known.values()}
    outstanding=_unresolved_uploads(folder,root,team,state['索引'],known,by_sha)
    return dict(实物=files,按摘要=by_sha,路径=paths,索引=index,未登记=unknown,未决=outstanding,目录摘要=proof)


def _intake_screen(folder,binding,groups,remote):
    """The public summary contains codes and version IDs, never local paths or source bodies."""
    summaries=[]
    ready=[]
    for item in groups:
        vid=item['版本号']
        row={k:item[k] for k in ('版本号','状态','代码','原因')}
        summaries.append(row)
        if item['状态']!='合格':continue
        obj=item['原件']
        pk=item['政策键']
        known=remote['索引'].get(pk)
        sha=obj['摘要值']
        target,old=_archive_paths(binding['目标'],obj)
        if known:
            if (known['摘要值']==sha and known['大小']==obj['大小'] and not known.get('附件标识')
                and all((known.get(k) or '')==(v or '') for k,v in item['身份'].items())):
                row.update(状态='复用',代码='PDF_INDEXED',原因='已在册且目录相符，禁止重传')
            else:row.update(状态='隔离',代码='PDF_REVISION',原因='在册版本或身份不同，须单独核实变更')
        elif sha in remote['按摘要'] or any(x.casefold() in remote['路径'] for x in (target,old)):
            row.update(状态='隔离',代码='PDF_REMOTE',原因='已有同摘要或同名文件，禁止重复上传')
        else:
            try:
                choice=_team_choices([item['身份']],remote['索引'],remote['按摘要'])[pk][1]
                if choice['处置']=='补抓缺失':
                    root,_=_collab_home(readonly=True)
                    pending=_guard_path(root/('pending-'+_fp([binding['空间标识'],binding['根目录标识']])+'-'+pk+'.json'))
                    if pending.exists():choice['处置']='本机已取待归档'
                ok=_solo_ready(binding,folder,obj,pk,choice)
                staged=_guard_path(folder/'续查'/'待上传'/obj['相对目录']/obj['文件名'])
                if staged.exists() and _evidencecare_bytes(staged,{})!=(sha,obj['大小']):ok=False
            except (OSError,ValueError,KeyError,AttributeError,TypeError):ok=False
            if not ok:row.update(状态='隔离',代码='PDF_SOURCE',原因='同源、暂存或待归档凭据不一致')
            else:
                row.update(状态='待归档',代码='PDF_NEW',原因='本机已有原件，待逐件申请')
                ready.append(_intake_pin(item))
    return summaries,ready


def _intake_next(folder,binding,job,order,state,remote,scan,*,remember=False):
    manifest=_intake_list(folder,binding,job,order)
    items={x['版本号']:x for x in scan}
    summaries,_=_intake_screen(folder,binding,scan,remote)
    status={x['版本号']:x for x in summaries}
    results=[]
    first=None
    unsettled=remote['未决']
    unknown=remote['未登记']
    issues=[]
    for pin in manifest['清单']:
        vid=pin['版本号']
        sha=pin['摘要值']
        cur=items.get(vid)
        row=_intake_record(pin,state)
        detail=dict(版本号=vid,摘要前缀=sha[:12])
        results.append(detail)
        if row and _intake_marker(folder,order,pin,row):
            detail.update(状态='已复验',登记号=row['记录号'])
            continue
        held=_intake_hold(order,pin)
        if held or not _intake_match(pin,cur):
            if row or sha in unsettled:
                issues.append('发送后资料或许可变化，保留原票核实')
                detail.update(状态='暂停对账',代码='PDF_PIN_CHANGED',原因=issues[-1])
            else:
                if remember and not unknown:_intake_hold(order,pin,'PDF_PIN_CHANGED')
                detail.update(状态='隔离',代码=held or 'PDF_PIN_CHANGED',原因='材料或许可变化，本指令不再采用')
            continue
        if row:
            detail.update(状态='待复验',登记号=row['记录号'])
        elif sha in unsettled:
            detail.update(状态='核对原票')
        elif status[vid]['状态']!='待归档':
            if remember and not unknown:_intake_hold(order,pin,status[vid]['代码'])
            detail.update(状态='隔离',代码=status[vid]['代码'],原因=status[vid]['原因'])
            continue
        else:detail.update(状态='待归档')
        if first is None:first=(pin,cur,detail)
    if unsettled or unknown:
        if first is None or first[2]['状态']!='核对原票' or set(unsettled)!={first[0]['摘要值']}:
            issues.append('存在其他未登记文件或未决传输，暂停整批')
        else:
            pin,cur,detail=first
            same=remote['按摘要'].get(pin['摘要值'],[])
            path=_archive_paths(binding['目标'],cur['原件'])[0]
            if not (len(same)==1 and unknown=={same[0]['文件标识']} and same[0]['远端路径']==path
                    and same[0]['大小']==pin['大小'] and not same[0].get('封装摘要')):
                issues.append('原传输结果或实物尚未核清，禁止再次发送')
    step='暂停对账' if issues else first[2]['状态'] if first else '本清单已处理'
    return dict(状态=step,下一件=first[0]['版本号'] if first and not issues else '',明细=results,
                清单号=manifest.get('原清单号') or _fp(manifest),阻塞原因=issues,已复验数=sum(r['状态']=='已复验' for r in results),
                本批隔离数=sum(r['状态']=='隔离' for r in results),预筛隔离=manifest['隔离'],
                预筛复用=manifest['复用'],预筛跳过数=manifest['跳过数'],超限留待下批=manifest['超限数'],
                待复验数=sum(r['状态']=='待复验' for r in results),
                未结数=sum(r['状态'] not in ('已复验','隔离') for r in results),
                实物净变化=len(remote['实物'])-manifest['实物数'],索引净变化=len(remote['索引'])-manifest['索引数'],
                批准数=len(results),签发前实物数=manifest['实物数'],签发前索引数=manifest['索引数'])


def _intake_context(a,binding,job,order,rows,folder,*,reserve=False):
    check=_board_check
    _intake_binding(binding,job)
    root,_=_collab_home(readonly=True)
    def check_db(con):
        check(_intake_folder(con,binding,job)==folder,'不是本轮已登记批次')
        if getattr(a,'run',None):
            return _intake_live(con,binding,job,order,a.run,reserve)
        check(not _auto_pending(con,_auto_scope(binding)),'先核实本机原业务包')
    left=_checkup_db(root,'automation.sqlite3',check_db)
    prior=_checkup_db(root,'boards.sqlite3',lambda db:{r[0] for r in db.execute(
        'SELECT rid FROM known WHERE tab=?',(_fp(binding['表标识']),))})
    check(prior<={r['记录号'] for r in rows},'本轮总表缺少已知记录')
    return left


def _intake_gate(a,folder,binding,job,order,rows,state):
    """Every solo invocation recomputes the next authorized file, regardless of history gaps."""
    check=_board_check
    reserve=a.step=='authorize'
    _intake_context(a,binding,job,order,rows,folder,reserve=reserve)
    remote=_intake_remote(folder,a,binding,state,job,rows)
    signed=_intake_list(folder,binding,job,order)
    scan=_newdoc_scan(folder,job,_solo_attempts(folder),signed,only=[p['版本号'] for p in signed['清单']])
    view=_intake_next(folder,binding,job,order,state,remote,scan,remember=True)
    if order['结果']=='连续采集':
        _cycle_gate(folder,binding,job,order,state,a,view,signed)
    check(view['下一件']==a.version,'非当前获准件或存在未决传输，先用 intake next 对账')
    if a.step!='plan':
        check(view['状态']=={'verify':'待复验','settle':'核对原票','authorize':'待归档'}[a.step],
              '操作与当前上传或回读阶段不符')
    cur=next(v for v in scan if v['版本号']==a.version)
    return cur['原件'],cur['身份'],_intake_pin(cur)


def _intake_approve(binding,rows,row):
    """Validate the private approval manifest again at the single-writer boundary."""
    state=_board_state(rows,binding['表标识'])
    job=state['现状'][row['任务号']]
    root,_=_collab_home(readonly=True)
    folder=_checkup_db(root,'automation.sqlite3',lambda con:_intake_folder(con,binding,job))
    manifest=_intake_list(folder,binding,job,row)
    if '试点' in manifest:_pilot_quiet(binding)
    if row['结果']=='连续采集':_cycle_approve(folder,binding,job,state,manifest,row)
    scan={item['版本号']:item for item in _selection_scan(folder,job,_solo_attempts(folder))}
    _board_check(all(_intake_match(p,scan.get(p['版本号'])) for p in manifest['清单']),
                 '清单材料变化，请在批准前重新预览')


def _intake_index(folder,binding,job,command,a,limits):
    check=_board_check
    check(a.event=='index' and a.data,'批量授权仅限本清单的原件登记与必要续期')
    manifest=_intake_list(folder,binding,job,command)
    doc=read(_guard_path(a.data))
    pins=[p for p in manifest['清单'] if p['摘要值']==doc.get('摘要值')]
    check(len(pins)==1,'回执不在本轮批准清单')
    pin=pins[0]
    item=next((x for x in _newdoc_scan(folder,job,limits.get('历史缺证',[]),manifest) if x['版本号']==pin['版本号']),None)
    check(_intake_match(pin,item),'已核销原件或授权范围发生变化')
    check(doc.get('大小')==pin['大小'] and policy_key(doc)==pin['政策键'] and doc.get('已核') is True and
          a.data==folder/'logs'/('solo-index-'+_fp(doc)+'.json'),'索引输入必须来自本件的原始核销输出')
    note=read(_guard_path(folder/'续查'/('上传断点-'+pin['摘要值']+'.json')))
    _intake_receipt(binding,job,command,note['运行号'],doc)
    proof=read(_guard_path(folder/'logs'/('solo-verified-'+_fp([job['记录号'],doc])+'.json')))
    check(proof==dict(原运行号=note['运行号'],原件=doc,任务头=job['记录号'],批量指令=command['记录号']),
          '须按当前指令、任务头和原票重新核销')


def _intake_selftest():
    """Real disk, synthetic sources, no binding, no writes to a production database."""
    with tempfile.TemporaryDirectory() as d:
        folder=Path(d).resolve()
        (folder/'evidence').mkdir()
        job=dict(地区='示例省/演示市')
        plan=dict(地区与检索组=[job])
        plan['范围号']=digest(plan)
        write(folder/'plan.json',plan)
        data=dict(范围号=plan['范围号'],文件版本=[],附件=[])
        for i in range(1,4):
            rel='evidence/doc%d.pdf'%i
            raw=f'%PDF-1.7\n{i} 0 obj\n<<>>\nendobj\n%%EOF'.encode()
            (folder/rel).write_bytes(raw)
            data['文件版本'].append(dict(发文地区=job['地区'],地区='演示市',发文层级='市级',制发机关='示例部门',
                标题='虚构方案'+str(i),本件文号='示例〔2025〕'+str(i)+'号',原文链接='https://example.gov.cn/'+str(i)+'.pdf',
                原件定位='第一页',公开归档=i!=2,正文='完整',状态='现行有效',版本号='V%03d'%i,
                原件路径=rel,摘要值=hashlib.sha256(raw).hexdigest()))
        write(folder/'results.json',data)
        scan=_selection_scan(folder,job,[])
        _board_check([x['状态'] for x in scan]==['合格','隔离','合格'],'单件隔离自检未通过')
        pin=_intake_pin(scan[0])
        (folder/'evidence/doc1.pdf').write_bytes(b'invalid')
        newer=_selection_scan(folder,job,[])
        _board_check(not _intake_match(pin,newer[0]) and _intake_match(_intake_pin(scan[-1]),newer[-1]),
                     '清单变化检查未通过')
        return dict(虚构演练=True,离线通过=True,预筛合格=2,预筛隔离=1,损坏后剩余=1,允许上传=False,总表已更改=False)


def _intake_run(a):
    if a.action=='selftest':return _intake_selftest()
    check=_board_check
    binding=_auto_identity(a,inspect_only=True)
    folder=_evidencecare_path(a.folder,'dir')
    _evidencecare_path(folder/'logs','dir')
    check(not writer_pending(binding),'请先确认在途写入')
    rows=board_read(a.sheet)
    state=_board_state(rows,binding['表标识'])
    job=state['现状'].get(a.task)
    owner=_intake_binding(binding,job)
    check(job['记录号']==a.head and _ops_job(state,binding)==job,'请核对本人的唯一执行中任务与最新任务头')
    command=_order_current(state,job)
    check(not command or command['结果']!='连续采集','已有连续指令，请使用 cycle 核对本轮')
    active=command and command['结果']=='批量归档'
    if a.action in ('next','report'):check(active,'未见本轮批量归档指令')
    check(not _solo_paused(state,job),'任务暂停，不能批量归档')
    left=_intake_context(a,binding,job,command,rows,folder)
    remote=_intake_remote(folder,a,binding,state,job,rows)
    gaps=_solo_attempts(folder)
    scan=_selection_scan(folder,job,gaps,only=json.loads(command['数据'])['对象'].split('@')[0].split(',') if active else None)
    base=dict(任务号=a.task,任务头=a.head,历史缺证数=len(gaps),实物数=len(remote['实物']),索引数=len(remote['索引']),
              未入索引数=len(remote['未登记']),未决传输数=len(remote['未决']),允许上传=False,允许直接写表=False,
              总表已更改=False,允许自动验收=False,允许提交=False)
    if a.action in ('next','report'):
        view=_intake_next(folder,binding,job,command,state,remote,scan,remember=a.action=='next')
        if left is not None:
            view['有效余秒']=left
            if left<=120 and view['状态']=='待归档':
                view.update(状态='保留收尾时间',下一件='')
            if a.plan and view['下一件']:
                current=argparse.Namespace(**vars(a),version=view['下一件'],step='plan')
                view['单件计划']=_solo_run(current)
                if view['状态']=='核对原票' and not view['单件计划'].get('原运行号'):
                    view.update(状态='暂停对账',下一件='',阻塞原因=['原票缺失或与上传断点不符，禁止核销或重传'])
                    del view['单件计划']
        return {**base,**view}
    requested=a.version
    check(1<=a.limit<=20 and len(set(requested))==len(requested)<=a.limit and
          all(re.fullmatch('V[0-9]{3}',v) and v!='V000' for v in requested),'限额须为 1 至 20，指定编号不重复且不超限')
    if requested:
        scan=[x for x in scan if x['版本号'] in requested]
        check(len(scan)==len(requested),'指定版本不存在或无法唯一定位')
    summaries,eligible=_intake_screen(folder,binding,scan,remote)
    if requested:eligible.sort(key=lambda p:requested.index(p['版本号']))
    chosen=eligible[:a.limit]
    manifest=dict(格式='archive-1',归属=owner,任务头=a.head,范围号=_evidencecare_scope(folder),
                  清单=chosen,隔离=_intake_issues(summaries),实物数=base['实物数'],索引数=base['索引数'],
                  复用=[x['版本号'] for x in summaries if x['状态']=='复用'],
                  跳过数=sum(x['状态']=='跳过' for x in summaries),超限数=len(eligible)-len(chosen))
    seal=_fp(manifest)
    stop=bool(base['未入索引数'] or base['未决传输数'])
    result=dict(**base,明细=summaries,清单号=seal,建议版本=[p['版本号'] for p in chosen] if not stop else [],
                统计=dict(Counter(x['状态'] for x in summaries)),超限留待下批=len(eligible)-len(chosen),
                差量行数=0,状态='先核实未决传输或实物' if stop else '仅预览，尚未授权')
    if a.action=='preview':return result
    check(not stop,'先对账，禁止在未决发送或未登记实物上签发新批次')
    if active:
        _intake_list(folder,binding,job,command)
        return {**result,'状态':'本轮已有批量指令，不扩充清单，请先核对原指令','建议版本':[]}
    if not chosen:return {**result,'状态':'没有可独立归档的新主件'}
    check(not a.expect or seal==a.expect,'预览已变化，请重新核对清单')
    check(not a.out.resolve().is_relative_to(folder),'管理差量请存入原批次外私有目录')
    _solo_file(folder,'logs/intake-'+seal+'.json',manifest)
    a.mode='批量归档'
    a.issue=''
    a.object=','.join(result['建议版本'])+'@'+seal
    a.table_id=binding['表标识']
    return {**result,**_order_stage(a,rows,state,job)}


def _intake_receipt(binding,job,command,ticket,doc,*,install=False):
    """Freeze the settled node in the private client state, apart from editable workspace logs."""
    root,_=_collab_home(readonly=True)
    team=_fp([binding['空间标识'],binding['根目录标识']])
    name='intake-receipt-'+_fp([team,ticket,doc['摘要值']])+'.json'
    lease=_checkup_db(root,'leases.sqlite3',lambda con:con.execute(
        "SELECT owner,phase FROM leases WHERE team=? AND kind='上传' AND item=?",
        (team,doc['摘要值'])).fetchone())
    _board_check(lease==(hashlib.sha256(ticket.encode()).hexdigest(),'done'),'未见对应的已核销上传票')
    proof=dict(批准指令=command['记录号'],身份=_intake_binding(binding,job),回执摘要=_fp(doc))
    if install:
        _solo_file(root,name,proof)
        _solo_file(root,'intake-index-'+_fp([_auto_scope(binding),job['记录号'],doc])+'.json',dict(原运行号=ticket))
    _board_check(read(_guard_path(root/name))==proof,'上传核销回执与原件登记输入不一致')


def _intake_before_append(binding,rows,row):
    state=_board_state(rows,binding['表标识'])
    job=state['现状'].get(row['任务号'])
    command=_order_current(state,job)
    root,_=_collab_home(readonly=True)
    doc=json.loads(row['数据'])['文件']
    locator=_guard_path(root/('intake-index-'+_fp([_auto_scope(binding),job['记录号'],doc])+'.json'))
    if not locator.exists() and (not command or command['结果'] not in ('批量归档','连续采集')):return
    _board_check(command and command['结果'] in ('批量归档','连续采集'),'指令发生变化，保留原票等待负责人核对')
    record=read(locator)
    _intake_receipt(binding,job,command,record['原运行号'],doc)
    folder=_checkup_db(root,'automation.sqlite3',lambda con:_intake_folder(con,binding,job))
    manifest=_intake_list(folder,binding,job,command)
    pins=[p for p in manifest['清单'] if p['摘要值']==doc['摘要值'] and p['政策键']==policy_key(doc)]
    _board_check(len(pins)==1,'待登记件已超出批准范围')
    pin=pins[0]
    current=_newdoc_scan(folder,job,_solo_attempts(folder),manifest,only=[pin['版本号']])
    _board_check(len(current)==1 and _intake_match(pin,current[0]) and not _intake_hold(command,pin),
                 '登记前主件或归档许可有变化，请保留原票对账')
