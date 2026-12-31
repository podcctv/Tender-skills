"""Read-only inspection of the existing file inventory, including unlisted web derivatives."""
def _shelf_parser(sub):
    p=sub.add_parser('shelf',help='团队政策原件目录体检，不移动、不写表')
    p.add_argument('action',choices=['inspect'])
    for key in ('workspace','facts','sheet','snapshot','out'):
        p.add_argument('--'+key,required=True,type=Path)
    p.add_argument('--table-id',required=True)


def _shelf_run(a):
    check=_board_check
    observed=_auto_observation(a.facts)
    ident=_auto_identity(a,inspect_only=True)
    check(ident['角色']=='负责人','仅原负责人可查看团队整库体检')
    rows=board_read(a.sheet)
    state=_board_state(rows,a.table_id)
    files,unlisted,proof=_move_snapshot(a.snapshot,a,state,inventory=True)
    check(read(_guard_path(a.snapshot)).get('子表标识')==ident['子表标识'],'体检目录未核实原子表')
    root=state['配置']['目标']+'/'
    old={'国家级','省级','市级','县级','功能区'}
    groups=Counter()
    registered_dirs=set()
    unlisted_dirs=set()
    lines=[];reasons=set()
    dests=Counter()
    taken={x['远端路径'].casefold() for x in files.values()}
    for uid,f in sorted(files.items(),key=lambda kv:kv[1]['远端路径']):
        path=f['远端路径']
        _board_text(path)
        rel=path[len(root):]
        kind=rel.split('/')[0]
        dest=_archive_target(path)
        if dest:
            directory=path.rsplit('/',1)[0]
            groups[directory]+=1
            (unlisted_dirs if uid in unlisted else registered_dirs).add(directory)
            dests[dest.casefold()]+=1
        if uid in unlisted:
            flag='网页待核销' if f.get('节点类型')=='网页' else '未入索引'
            todo=('核对原上传票、网页导出和转换凭据，保留原节点，按 isolate 核销并查无损封装'
                  if flag=='网页待核销' else '核对原传输和实际文件归属，按原路径核销，不重传')
            reasons.add(flag)
        elif dest:
            flag='旧目录已登记'
            todo='待完整预览，按政策目录整组原生移动'
        elif kind=='国家':
            flag='国家目录已登记'
            todo='保留原位置'
        else:
            flag='旧路径待核' if kind in old else '未知路径'
            todo='先核对发文地区、标题目录和实际层级'
            reasons.add(flag)
        lines.append([_fp(uid)[:12],rel,dest[len(root):] if dest and uid not in unlisted else '',flag,todo])
    if any(c>20 for c in groups.values()):reasons.add('单个政策目录超过20件')
    if any(n>1 or k in taken for k,n in dests.items()):reasons.add('目标路径冲突')
    try:_move_options(state['索引'])
    except ValueError:reasons.add('索引与旧路径或目标冲突')
    if any(r['状态']=='执行中' for r in state['现状'].values()):reasons.add('有执行中任务，须另核独占维护时段')
    root_node,_=_collab_home(readonly=True)
    tab=_fp(a.table_id)
    known=_checkup_db(root_node,'boards.sqlite3',lambda c:{r[0] for r in c.execute(
        'SELECT rid FROM known WHERE tab=?',(tab,))})
    check(known and known<={r['记录号'] for r in rows},'未查到本机基线或历史记录缺失')
    if (root_node/'board-writer.sqlite3').exists():
        def pending(c):
            prior=c.execute('SELECT size,content FROM baseline WHERE tab=?',(tab,)).fetchone()
            check(not prior or len(rows)>=prior[0] and _fp(rows[:prior[0]])==prior[1],
                  '总表的已确认历史行变动，请保留现场')
            return c.execute("SELECT count(*) FROM attempts WHERE tab=? AND state='pending'",(tab,)).fetchone()[0]
        if _checkup_db(root_node,'board-writer.sqlite3',pending):reasons.add('有未决总表写入')
    check(_auto_identity(a,inspect_only=True)==ident and rows==board_read(a.sheet)
          and observed==_auto_observation(a.facts) and observed['总表摘要']==hashlib.sha256(a.sheet.read_bytes()).hexdigest()
          and hashlib.sha256(_guard_path(a.snapshot).read_bytes()).hexdigest()==proof,
          '体检期间目录、绑定或总表变化，请重新导出')
    # Keep the original count for readers that expect only directories with registered items.
    summary=dict(实物数=len(lines),未入索引数=len(unlisted),旧标题目录数=len(registered_dirs),
                 旧标题目录总数=len(groups),已登记旧标题目录数=len(registered_dirs),
                 含未登记实物旧标题目录数=len(unlisted_dirs),分类=dict(Counter(r[3] for r in lines)),
                 目录快照=proof,需先处理=sorted(reasons),已移动=False,允许直接移动=False,总表已更改=False,
                 下一步='先核实阻塞项，保留原路径' if reasons else
                        '核实无在途传输和独占时段后运行 board relocate 预览' if groups else '已读实物无旧目录待迁移')
    a.out.mkdir(exist_ok=False,parents=True)
    _catalog_csv(a.out/'目录体检.csv','标识摘要 当前相对路径 建议相对路径 分类 下一步'.split(),lines)
    write(a.out/'目录体检.json',summary)
    return summary
