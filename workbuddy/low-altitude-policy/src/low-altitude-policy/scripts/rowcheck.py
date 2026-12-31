"""Read-only coordinates and byte checks for a single pending owner operation."""
def _rowcheck_parser(sub):
    p = sub.add_parser('rowcheck', help='只读计算单行坐标或复核已获准的待写内容')
    cmd = p.add_subparsers(dest='rowcheck_cmd', required=True)
    locate = cmd.add_parser('locate')
    locate.add_argument('--sheet', type=Path, required=True)
    locate.add_argument('--step', choices=('prepare','confirm','resolve'), required=True)
    payload = cmd.add_parser('payload')
    for k in ('workspace','sheet','facts','window','grant'):
        payload.add_argument('--'+k, type=Path, required=True)


def _rowcheck_cells(win,event):
    """Accept a flat row or a single-row matrix. Zero, whitespace and False are populated."""
    if '目标单元格' not in win:
        return
    cells=win['目标单元格']
    if isinstance(cells,list) and len(cells)==1:
        cells=cells[0]
    _board_check(isinstance(cells,list) and len(cells)==18 and (
        all(c is None or c=='' for c in cells) if event is None
        else cells==[event[k] for k in BOARD_FIELDS]),'目标单元格须是实测的完整 18 列，且与当前步骤一致')


def _rowcheck_locate(rows,step):
    used=len(rows)+1
    after=step=='confirm'
    _board_check(not after or rows,'缺少写入后尾行')
    n=used if after else used+1
    return dict(步骤=step,总行数=used,数据行数=len(rows),已用区域=f'A1:R{used}',目标区域=f'A{n}:R{n}',
                目标行=n,目标起始行索引=n-1,目标起始列索引=0,应为空行=not after,
                已实测表区=False,允许写入=False,仅供定位=True)


def _rowcheck_digest(path,limit):
    _board_check(_guard_path(path).stat().st_size<=limit,'本机核对文件过大')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rowcheck_run(a):
    check=_board_check
    rows=board_read(_guard_path(a.sheet))
    if a.rowcheck_cmd=='locate':
        return _rowcheck_locate(rows,a.step)
    check(a.rowcheck_cmd=='payload','未知复核步骤')
    ident=_auto_identity(a,inspect_only=True)
    root,node=_collab_home(readonly=True)
    check(ident['角色']=='负责人' and ident['负责人节点']==node==ident['节点'],'仅绑定负责人本机可复核许可')
    table=ident['表标识']
    tab=_fp(table)
    check(_guard_path(a.grant).stat().st_size<=4*1024*1024,'许可文件过大')
    grant=read(a.grant)
    check(isinstance(grant,dict) and grant.get('允许写入') is True,'缺少 prepare 原始许可')
    def journal(con):
        pending=con.execute("SELECT rid,proof,started FROM attempts WHERE tab=? AND state='pending'",(tab,)).fetchall()
        check(len(pending)==1 and pending[0][0]==grant.get('记录号'),'本机无匹配的唯一在途记录，禁止重发')
        check(con.execute('SELECT digest FROM payload_checks WHERE tab=?',(tab,)).fetchone()==(_fp(grant),),
              '许可被修改、已更换或缺少原始凭据')
        check(con.execute('SELECT size,content FROM baseline WHERE tab=?',(tab,)).fetchone()==(len(rows),_fp(rows)),
              '总表前缀与本机原许可不符')
        return pending[0]
    rid,proof,started=_checkup_db(root,'board-writer.sqlite3',journal)
    inputs=((a.sheet,_BOARD_BYTES,'快照SHA256'),(a.facts,4194304,'事实SHA256'),(a.window,32768,'表区SHA256'))
    def verify_inputs():
        check(all(_rowcheck_digest(p,n)==grant.get(k) for p,n,k in inputs),'必须使用 prepare 原始快照、事实与表区文件')
    verify_inputs()
    win=read(a.window)
    loc=_rowcheck_locate(rows,'prepare')
    check(all(win.get(k)==ident[k] for k in ('表标识','子表标识'))
          and all(win.get(k)==loc[k]==grant.get(k) for k in ('目标区域','已用区域'))
          and win.get('目标全空') is True and grant['目标行']==loc['目标行']
          and win['容量行数']>=loc['目标行'] and win['容量列数']>=18,'原许可与实测表区不符')
    _rowcheck_cells(win,None)
    path=Path(grant['写入文件'])
    check(path.parent==root and _rowcheck_digest(path,_BOARD_LINE)==grant['写入SHA256'],
          '写入文件不在原位置或摘要不符')
    body=grant['数据行']
    check(grant['含表头'] is False and (grant['写入行数'],grant['写入列数'])==(1,18)
          and path.read_bytes()==body.encode('utf-8') and not body.startswith('\ufeff')
          and '\n' not in body and '\r' not in body,'载荷须为原始无表头 UTF-8 单行')
    cells=next(csv.reader([body],strict=True))
    check(len(cells)==18 and cells!=BOARD_FIELDS,'载荷列数错误或含表头')
    event=_board_row(dict(zip(BOARD_FIELDS,cells)),{r['记录号'] for r in rows})
    check(event['记录号']==rid and _fp([ident['子表标识'],node,loc['目标区域'],_fp(rows),event])==proof,
          '本机在途凭据与待写数据不一致')
    state=_board_state(rows,table)
    _board_state(rows+[event],table)
    known=_checkup_db(root,'boards.sqlite3',lambda c:{
        r[0] for r in c.execute('SELECT rid FROM known WHERE tab=?',(tab,))})
    check(known=={r['记录号'] for r in rows},'已观察到不同的历史，先核对远端结果')
    verify_inputs()
    check(_rowcheck_digest(path,_BOARD_LINE)==grant['写入SHA256'],'核验期间载荷已变化')
    check(_checkup_db(root,'board-writer.sqlite3',journal)==(rid,proof,started),'核验期间在途状态已变化')
    observed=_board_deadline(win['读取时间'].replace('Z','+00:00'))
    now=_board_time()
    age=(now-observed).total_seconds()
    check(-5<=age<=60 and -5<=now.timestamp()-started<=60,'表区或许可超时，保留在途，先查写入结果')
    _write_fresh(state,event,now)
    return dict(写前复核通过=True,原许可可用=True,允许写入=False,重新发证=False,已执行写入=False,
                目标区域=loc['目标区域'],目标行=loc['目标行'],写入SHA256=grant['写入SHA256'],
                记录号=rid,含表头=False,写入行数=1,写入列数=18,
                状态='仅复核本地原许可。只在确认尚未发出请求且现场无变化时沿用原许可一次，结果不明禁止重发')
