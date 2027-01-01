"""Recover a lost response to one owner append. Never send a write or release an unknown result."""


def _reconcile_parser(sub):
    cmd=sub.add_parser('reconcile',help='仅核对本机已获准的单行写入结果，绝不重写').add_subparsers(
        dest='reconcile_cmd',required=True)
    cmd.add_parser('selftest')
    auto=cmd.add_parser('resume',allow_abbrev=False)
    for k in ('workspace','sheet','facts','window'):
        auto.add_argument('--'+k,type=Path,required=True)
    for step in ('inspect','recover'):
        p=cmd.add_parser(step,allow_abbrev=False)
        for k in ('workspace','sheet','facts'):
            p.add_argument('--'+k,type=Path,required=True)
        if step=='recover':
            p.add_argument('--grant',type=Path,required=True,help='原 prepare 完整输出')
            p.add_argument('--window',type=Path,required=True,help='独立实测 confirm 表区，含目标单元格 18 格')
            src=p.add_mutually_exclusive_group(required=True)
            src.add_argument('--packet',type=Path)
            src.add_argument('--delta',type=Path)
            p.add_argument('--human',action='store_true',help='仅限负责人原管理差量')


def _reconcile_save(con,root,tab,a,grant):
    # Pin the original permit before the writer transaction commits. Never retain an account credential.
    channel='packet' if getattr(a,'packet',None) else 'delta'
    source=getattr(a,channel,None)
    if not source or (channel=='delta' and not getattr(a,'human',False)):return
    digest=_fp(grant)
    name='reconcile-'+digest+'.json'
    _solo_file(root,name,grant)
    con.execute('CREATE TABLE IF NOT EXISTS reconcile_cache(tab TEXT PRIMARY KEY,digest TEXT,channel TEXT,src TEXT,sha TEXT)')
    con.execute('INSERT OR REPLACE INTO reconcile_cache VALUES(?,?,?,?,?)',
                (tab,digest,channel,str(Path(source).absolute()),_rowcheck_digest(Path(source),_BOARD_BYTES)))


def _reconcile_resume(a):
    ident=_auto_identity(a,inspect_only=True)
    root,_=_collab_home(readonly=True)
    tab=_fp(ident['表标识'])
    current=_reconcile_journal(root,tab)
    _board_check(current,'无在途写入，请先 inspect')
    def saved(con):
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reconcile_cache'").fetchone():
            return con.execute('SELECT channel,src,sha FROM reconcile_cache WHERE tab=? AND digest=?',
                               (tab,current[3])).fetchone()
    cache=_checkup_db(root,'board-writer.sqlite3',saved)
    _board_check(cache and cache[0] in ('packet','delta'),'本机无相符原许可，请用原凭据复核')
    channel,src,sha=cache
    _board_check(_rowcheck_digest(Path(src),_BOARD_BYTES)==sha,'原包或原管理差量已变化')
    original=argparse.Namespace(**{**vars(a),'reconcile_cmd':'recover','grant':root/('reconcile-'+current[3]+'.json'),
                                  'packet':None,'delta':None,'human':channel=='delta',channel:Path(src)})
    return _reconcile_run(original)


def _reconcile_journal(root,tab,target=None):
    """Read the writer's existing proof. Only the latest prepare still has a pinned grant."""
    db='board-writer.sqlite3'
    if not _guard_path(root/db).exists():
        return None
    def lookup(con):
        pending=con.execute("SELECT rid FROM attempts WHERE tab=? AND state='pending'",(tab,)).fetchall()
        _board_check(len(pending)<=1 and (not target or not pending or pending==[(target,)]),
                     '存在不同的在途写入，保留原记录')
        if not target and not pending:
            return None
        rid=target or pending[0][0]
        attempt=con.execute('SELECT proof,started,state FROM attempts WHERE tab=? AND rid=?',(tab,rid)).fetchone()
        baseline=con.execute('SELECT size,content FROM baseline WHERE tab=?',(tab,)).fetchone()
        _board_check(attempt and attempt[2] in ('pending','confirmed') and baseline and
                     count(baseline[0]),'缺少原许可或原许可已撤销，禁止重写')
        pinned=con.execute('SELECT digest FROM payload_checks WHERE tab=?',(tab,)).fetchone()
        _board_check(pinned,'缺少原始许可摘要，保留在途记录')
        return rid,attempt,baseline,pinned[0]
    return _checkup_db(root,db,lookup)


def _reconcile_match(rows,identity,journal):
    """Return a candidate, never a permission. Compare ordered content, not just the last ID."""
    rid,(proof,_,state),base,_=journal
    known=len(rows),_fp(rows)
    if state=='pending' and known==base:
        return '未见目标行'
    prior=rows[:-1]
    if not rows or base!=(known if state=='confirmed' else (len(prior),_fp(prior))):
        return '历史前缀或行数冲突'
    tail=rows[-1]
    address=_rowcheck_locate(rows,'confirm')['目标区域']
    if (tail['记录号']!=rid or tail['操作端']!=identity['成员名'] or
            proof!=_fp([identity['子表标识'],identity['节点'],address,_fp(prior),tail])):
        return '尾行或原写入凭据冲突'
    return '已见原许可尾行'


def _reconcile_packet(a,ident,root,rows,confirmed):
    """Keep the two source channels distinct. Never reconstruct a packet from an exported row."""
    event=rows[-1]
    check=_board_check
    if a.packet is None:
        check(a.human and board_read(a.delta)==[event],'请提供已获负责人确认的单行原管理差量')
        check((event['类型'],event['动作']) in {
            ('任务','发布'),('任务','通过'),('任务','退回'),('任务','改派'),('指令','下达'),
            ('导航','维护'),('迁移','迁移'),('草稿','提议')},'管理通道不接受采集请求')
        return
    _auto_subject(event,ident['成员名'])
    check(not a.human and a.packet==root/_auto_name(event) and _auto_incoming(a,ident,rows)==event,
          '须使用本机原始投递包')
    def queued(con):
        query=('SELECT rowdata FROM issue_outbox WHERE scope=? AND rid=?' if event['类型']=='异常' else
               'SELECT rowdata FROM outbox WHERE scope=? AND rid=?')
        found=con.execute(query,(_auto_scope(ident),event['记录号'])).fetchone()
        if found:
            _board_data(found[0])
            return json.loads(found[0])==event
        return confirmed
    check(_checkup_db(root,'automation.sqlite3',queued),'原始队列凭据缺失或不一致，保留待核')


def _reconcile_recover(a,root,ident,rows,journal,inputs):
    check=_board_check
    rid,(_,started,state),_,pinned=journal
    confirmed=state=='confirmed'
    event=rows[-1]
    grant=read(a.grant)
    check(_fp(grant)==pinned and grant.get('记录号')==rid and grant.get('允许写入') is True,
          '原始许可丢失、已更换或被修改')
    path=Path(grant['写入文件'])
    check(path.parent==root and _rowcheck_digest(path,_BOARD_LINE)==grant['写入SHA256'],
          '原单行文件不在本机原位置或摘要不符')
    body=grant['数据行']
    loc=_rowcheck_locate(rows,'confirm')
    check(grant.get('目标行')==loc['目标行'] and grant.get('目标区域')==loc['目标区域']
          and grant.get('已用区域')==f'A1:R{len(rows)}' and grant['含表头'] is False
          and (grant['写入行数'],grant['写入列数'])==(1,18)
          and path.read_bytes()==body.encode('utf-8') and not body.startswith('\ufeff')
          and '\n' not in body and '\r' not in body
          and list(csv.reader([body],strict=True))==[[event[k] for k in BOARD_FIELDS]],
          '原许可、无表头单行载荷或目标区域与回读不符')
    win=read(a.window)
    check(isinstance(win,dict) and '目标单元格' in win and win.get('目标全空') is False
          and all(win.get(k)==ident[k] for k in ('表标识','子表标识'))
          and all(win.get(k)==loc[k] for k in ('已用区域','目标区域'))
          and all(count(win.get(k)) and win[k]>=n for k,n in (('容量行数',loc['目标行']),('容量列数',18))),
          '缺少独立实测的尾行 18 格，或表区不符')
    _rowcheck_cells(win,event)
    args=argparse.Namespace(**{**vars(a),'action':'confirm','table_id':ident['表标识']})
    _reconcile_packet(args,ident,root,rows,confirmed)
    if event['类型']=='任务' and event['状态']=='执行中':
        _board_current(_board_state(rows,ident['表标识']),ident['节点'],event['任务号'],rid)
    check(_auto_identity(a,inspect_only=True)==ident and board_read(a.sheet)==rows
          and all(_rowcheck_digest(p,n)==d for p,n,d in inputs)
          and _rowcheck_digest(path,_BOARD_LINE)==grant['写入SHA256']
          and _reconcile_journal(root,_fp(ident['表标识']),rid)==journal,
          '复核期间输入或本机在途状态变化，重新读取')
    now=_board_time()
    for data,limit in ((read(a.facts),180),(win,60)):
        seen=_board_deadline(data['读取时间'].replace('Z','+00:00'))
        check(seen.timestamp()>=started and -5<=(now-seen).total_seconds()<=limit,
              '请在原申请之后重新导出整表并独立读取真实目标行')
    # The writer repeats the binding, row, time and prefix checks in its own locked transaction.
    # Only its original confirm path may commit a local receipt and retire an exact issue packet.
    ack=auto_run(args)
    check(ack.get('允许写入') is False and ack.get('记录号')==rid and ack.get('整表前缀已核')
          and ack.get('尾行18列已核'),'本机确认待核，禁止重发')
    args.action='verify'
    verify=board_run(args)
    check(verify['记录号']==[rid] and verify['已核条数']==1 and verify['状态']=='输入回读一致',
          '确认后独立核对未通过，禁止重发')
    return dict(状态='已确认尾行复核一致' if confirmed else '已核对原许可并确认尾行',
                本机已确认=True,重复确认=confirmed,记录号=rid,在途记录号=None,
                目标区域=loc['目标区域'],需实测尾行=False,整表前缀已核=True,尾行18列已核=True,
                回读结果=verify['状态'],已核条数=1,
                **{k:ack[k] for k in ('异常已核销包数','异常待回读包数','异常同步提醒') if k in ack})


def _reconcile_selftest():
    identity=dict(成员名='演练',子表标识='grid',节点='device')
    base=[dict(记录号='first'),dict(记录号='second')]
    tail=dict(记录号='third',操作端='演练')
    proof=_fp(['grid','device','A4:R4',_fp(base),tail])
    pending=('third',(proof,1,'pending'),(2,_fp(base)),'digest')
    rows=base+[tail]
    done=('third',(proof,1,'confirmed'),(3,_fp(rows)),'digest')
    _board_check(_reconcile_match(base,identity,pending)=='未见目标行'
                 and _reconcile_match(rows,identity,done)==_reconcile_match(rows,identity,pending)=='已见原许可尾行'
                 and all(_reconcile_match(other,identity,pending)!='已见原许可尾行' for other in
                         [base[::-1]+[tail],rows+[tail],base+[dict(tail,结果='变动')],base[:1]]),
                 '尾行与前缀反例未通过')
    return dict(状态='离线通过',离线通过=True,虚构演练=True,范围='前缀、尾行、缺行、重复与冲突判别')


def _reconcile_run(a):
    check=_board_check
    flags=dict(允许写入=False,允许开工=False,允许自动重发=False,总表已更改=False)
    if a.reconcile_cmd=='selftest':
        return {**flags,**_reconcile_selftest()}
    if a.reconcile_cmd=='resume':return _reconcile_resume(a)
    recover=a.reconcile_cmd=='recover'
    check(recover or a.reconcile_cmd=='inspect','未知核对步骤')
    files=[(a.sheet,_BOARD_BYTES),(a.facts,4*1024*1024)]
    if recover:
        files.extend([(a.window,32768),(a.grant,4*1024*1024),(a.packet or a.delta,_BOARD_BYTES)])
    inputs=[(p,n,_rowcheck_digest(p,n)) for p,n in files]
    ident=_auto_identity(a,inspect_only=True)
    root,node=_collab_home(readonly=True)
    check(ident['角色']=='负责人' and ident['已登记'] and not ident['多人协作']
          and ident['负责人节点']==node==ident['节点'],'仅限原绑定单机负责人核对')
    tab=_fp(ident['表标识'])
    rows=board_read(a.sheet)
    known=_checkup_db(root,'boards.sqlite3',lambda con:{
        r[0] for r in con.execute('SELECT rid FROM known WHERE tab=?',(tab,))})
    target=None
    if recover:
        grant=read(a.grant)
        check(isinstance(grant,dict) and present(grant.get('记录号')),'缺少 prepare 原始许可')
        target=grant['记录号']
    journal=_reconcile_journal(root,tab,target)
    check(all(_rowcheck_digest(p,n)==d for p,n,d in inputs),'回读材料已变化，请重新读取')
    flags.update(本机已确认=False,在途记录号=None,目标区域=None,需实测尾行=False)
    if not journal:
        check(not recover and known<={r['记录号'] for r in rows},'缺少原始许可或历史行减少，禁止重发')
        return dict(flags,状态='本机无在途写入')
    rid,(_,_,state),(size,_),_=journal
    status=_reconcile_match(rows,ident,journal)
    if not known<={r['记录号'] for r in rows}:
        status='历史行减少'
    if (status=='已见原许可尾行' and rows[-1]['类型']=='任务' and rows[-1]['状态']=='执行中'
            and _board_deadline(rows[-1]['期限'])<=_board_time()):
        status='已见执行中记录，但任务已过期，须负责人核对'
    if not recover:
        return dict(flags,状态=status,在途记录号=rid,目标区域=f'A{size+2}:R{size+2}',
                    需实测尾行=status=='已见原许可尾行')
    check(status=='已见原许可尾行',status+'，保留原记录，禁止重发')
    check({r['记录号'] for r in rows[:-1]}<=known and (state!='confirmed' or rid in known),
          '本机原历史不完整，保留待核')
    return {**flags,**_reconcile_recover(a,root,ident,rows,journal,inputs)}
