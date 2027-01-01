# Reports are local observations, never a grant, client receipt, or proof of acceptance.
def _stable_parser(sub):
    p=sub.add_parser('stability',help='核对本机版本与脱敏报告格式，离线演练巡检稳定性')
    p.add_argument('action',choices=('selftest','demo','version'))
    p.add_argument('--out',type=Path)
    p.add_argument('--preflight',type=Path)


def _stable_source(preflight=None):
    root=REF.parent
    def blob(file):
        return _guard_path(file).read_bytes().replace(b'\r\n',b'\n')
    code=blob(root/'scripts/batch.py')
    skill=blob(root/'SKILL.md')
    sha=hashlib.sha256(code).hexdigest()
    text=skill.decode('utf-8-sig')
    version,=re.findall(r'^version: "(\d+\.\d+\.\d+)"\s*$',text,re.M)
    inventory=_guard_path(REF/'release-files.json')
    data=dict(本机版本=version,脚本摘要=sha,发行核对='源码目录，未核发行',预检核对='未提供原始输出')
    if inventory.exists():
        index=read(inventory)
        _board_check(index['version']==version and index['name']=='low-altitude-policy'
                     and index['files']['scripts/batch.py']==sha
                     and index['files']['SKILL.md']==hashlib.sha256(skill).hexdigest(),'生效脚本或说明与本机发行清单不符')
        data['发行核对']='脚本及说明与本机发行清单一致'
    if preflight:
        try:
            p=_guard_path(preflight)
            _board_check(p.stat().st_size<=4194304,'预检记录过大')
            raw=p.read_bytes()
            res=read(p)
            status=res['status']
            old=res['local']
            remote=res.get('remote')
            parts=lambda v:tuple(map(int,v.split('.')))
            _board_check(p.read_bytes()==raw and inventory.exists() and res['skill']=='low-altitude-policy'
                         and res['active_version']==res.get('installed',old)==version and res['selftest']=='passed'
                         and Path(res['target'])==root and Path(res['instructions_path'])==root/'SKILL.md'
                         and res['instructions']==text.partition('<!-- POLICY_TASK -->')[2].strip()
                         and all(isinstance(v,str) and re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}',v)
                                 for v in (old,remote if remote is not None else old)),'预检与本机不符')
            _board_check((status=='current' and remote==old==version)
                         or (status=='updated' and remote==version and parts(old)<parts(version))
                         or (status in ('offline','unavailable') and old==version and remote is None)
                         or (status=='held' and old==version and parts(remote)>parts(old))
                         or (status=='local_newer' and old==version and parts(remote)<parts(old)),'版本变化与状态不符')
            data.update(预检核对='原输出与当前安装一致，调用时间另核',预检状态=status,预检前版本=old,远端版本=remote,
                        预检摘要=hashlib.sha256(raw).hexdigest())
        except (OSError,ValueError,KeyError,AttributeError,TypeError,RecursionError):
            data['预检核对']='预检缺失、无法读取或不一致，禁止据此报告升级成功'
    return data


def _stable_prefix(rows):
    return dict(数据行=len(rows),行指纹=_fp(rows))


def _stable_delta(rows,base):
    if not base:return {'已核前缀':None,'说明':'缺少起始快照，未推算新增行'}
    n=base['数据行']
    if not count(n) or n>len(rows) or base!=_stable_prefix(rows[:n]):
        return {'已核前缀':False,'说明':'快照范围缩小或历史不符，停写核实'}
    items=[]
    counts=Counter()
    categories=Counter()
    for number,row in enumerate(rows[n:],n+2):
        kind=row['类型']
        counts[kind]+=1
        detail=json.loads(row['数据'])['明细'] if kind=='异常' else []
        categories.update(x['类别'] for x in detail)
        short=row['记录号'][:10]
        items.append(dict(表格行号=number,类型=kind,记录号前缀=short if re.fullmatch('E[0-9a-f]{9}',short) else '略',
                          明细数=len(detail)))
    return dict(已核前缀=True,原含表头行数=n+1,现含表头行数=len(rows)+1,新增行数=len(items),
                分类行数=dict(counts),异常类明细数=sum(categories.values()),明细分类=dict(categories),新增记录=items,
                说明='两次完整导出之间的可见变化，按含表头的实际行号列示。不能推定全部由本轮产生。')


def _stable_markdown(doc):
    src=doc['版本依据']
    view=doc['核对']
    delta=doc['总表变化']
    local=view.get('本机巡检',{})
    history=view.get('运行记录')
    lines=['# 巡检核对报告','',f"**{doc['范围']}**　{doc['生成时间']}",'',
           f"本机版本 {src['本机版本']}，{src['发行核对']}。{src['预检核对']}。",
           f"脚本 SHA-256 为 {src['脚本摘要']}。"]
    if '预检状态' in src:
        lines.append(f"预检状态 {src['预检状态']}，预检前 {src['预检前版本']}，远端 {src['远端版本'] or '未核实'}。")
    if '本轮' in doc:
        r=doc['本轮']
        lines.extend(['',f"运行号前缀 {r['运行号前缀']}，窗口已结束，暂停原因 {r['暂停原因'] or '无'}。"
                      '客户端触发来源另核。未据此确认任务验收。'])
    lines.extend(['','## 总表与本机队列','',
                  f"总表 {view['总表含表头行数']} 行，含表头。数据 {view['总表数据行']} 行，任务状态 {view['任务状态']}。",
                  delta['说明']])
    if delta.get('已核前缀'):
        lines.append(f"前缀逐行一致。新增 {delta['新增行数']} 行，其中异常记录 {delta['分类行数'].get('异常',0)} 行，"
                     f"含 {delta['异常类明细数']} 条明细。")
        if delta['新增记录']:
            lines+=['','| 表格行号 | 类型 | 记录号前缀 | 异常明细数 |','|---:|---|---|---:|']
            for i in delta['新增记录'][:50]:
                lines.append(f"| {i['表格行号']} | {i['类型']} | {i['记录号前缀']} | {i['明细数']} |")
            if len(delta['新增记录'])>50:lines+=['','仅列前 50 行，完整清单见同目录 JSON。']
    lines+=['',local.get('断点','未核实本机断点')+'。']
    if '可执行数' in local:
        lines.append(f"尝试 {local['已留尝试数']} 次，可执行 {local['可执行数']} 项，受限待核 {local['受限待核数']} 项。")
    if '异常包总表已见数' in local:
        lines.extend([f"业务待回读 {local.get('待回读事件','未核')}，异常待回读 {local['异常待回读包数']}。"
                      f"其中整行一致 {local['异常包内容一致数']}，未见 {local['异常包总表未见数']}，"
                      f"同号冲突 {local['异常包同号冲突数']}。",
                      '已见记录须核原写入凭据。同号冲突停写。保留未回读原包，切勿重复收尾或重发。'])
    else:lines.append('队列未核实，不能视为已清空。')
    depot=view.get('资料入库')
    if depot:
        lines+=['','## 总表调度与资料入库','',f"当前索引 {depot['已登记索引数']} 个。实时实物另以完整目录回读为准。"]
        if depot['新增总表行'] is not None:
            lines.append(f"新增 {depot['新增总表行']} 行，其中草稿 {depot['新增草稿行']}、发布 {depot['新增发布行']}、续期 {depot['新增续期行']}、异常 {depot['新增异常行']}、原件登记 {depot['新增原件登记行']}。")
        info=view.get('总表调度')
        if info:lines.append(f"容量已满 {info['容量已满人数']} 人，待评判 {info['待评判数']} 项，可建议 {info['本轮可建议数']} 项，暂缓 {info['暂缓数']} 项。本次未发布。")
        lines+=['']+['- '+s for s in depot['待处理']]
    lines+=['','## 定时记录','']
    if isinstance(history,dict) and '定时次数' in history:
        lines.extend([history['范围说明']+'。',
                      f"样本内定时 {history['定时次数']} 次，成功 {history['定时成功次数']} 次，失败 {history['定时失败次数']} 次，"
                      f"限流 {history['定时限流次数']} 次。补跑 {history['补跑次数']} 次，手动 {history['手动次数']} 次。",
                      f"连续失败 {history['连续定时失败次数']} 次，连续限流 {history['连续定时限流次数']} 次。"
                      f"最近定时状态 {history.get('最近定时状态','未见')}，错误码 {history.get('最近定时错误码') or '无已核错误码'}。",
                      history['恢复提示']])
    else:lines.append('未取得完整可核的计划与运行记录，无法据此确认触发。')
    clock=doc.get('窗口核对')
    if clock:
        lines.extend(['','## 收尾窗口','',f"核对时有效余量 {clock['有效余秒']} 秒，最早限制为{clock['最早限制']}。"])
    sample=doc.get('采集效率')
    if sample:
        lines+=['','## 单轮采集','',sample['统计范围']+'。新增证据与实际闭合分别统计。','']
        for k in ('新增尝试数','新增重复检索次数','新增证据数','有效推进组数','已闭合数','重开数','停滞组数'):
            value=sample.get(k)
            lines.append('- '+k+'　'+(str(value) if value is not None else '无可比基线'))
    hotspots=view.get('常见异常',[])
    if hotspots:
        lines+=['','## 异常汇总','', '按可见历史统计。事件数与写表行数分开，处理状态需另核。','']
        for x in hotspots:
            lines.append(f"- {x['环节']} / {x['代码']} / {x['原因组']}　{x['事件数']} 次，{x['记录行数']} 行。{x['建议']}。")
    return '\n'.join(lines)+'\n'


def _stable_save(out,doc):
    # Reserve an empty private directory. A failed write must never replace an existing report.
    folder=out.absolute()
    _board_check(folder.parent.resolve()==folder.parent and folder.parent.is_dir(),'报告父目录须存在且无重定向')
    folder.mkdir(mode=0o700)
    try:
        write(folder/'运行报告.json',doc)
        with (folder/'运行报告.md').open('x',encoding='utf-8',newline='\n') as f:f.write(_stable_markdown(doc))
    except Exception:
        for name in ('运行报告.json','运行报告.md'):
            (folder/name).unlink(missing_ok=True)
        folder.rmdir()
        raise
    return {'报告已生成':True,'报告目录':str(folder)}


def _stable_check(a,result,rows,state):
    if not (getattr(a,'report_out',None) or getattr(a,'previous',None) or getattr(a,'preflight',None)
            or getattr(a,'report_auto',False)):return result
    result['版本依据']=_stable_source(getattr(a,'preflight',None))
    if result['角色']=='负责人':
        result['常见异常']=_issue_hotspots(state,a.task)
    if getattr(a,'previous',None):
        prev=board_read(_guard_path(a.previous))
        _board_check(prev and any(r['类型']=='配置' for r in prev),'旧快照缺少初始化行')
        result['总表变化']=_stable_delta(rows,_stable_prefix(prev))
        _board_check(result['总表变化']['已核前缀'],'旧快照与当前历史不符')
        result['资料入库']=_depot_status(result,rows,result['总表变化'])
    if getattr(a,'report_out',None):
        out=a.report_out.absolute()
        _board_check(not out.is_relative_to(_collab_home(readonly=True)[0]) and not out.is_relative_to(REF.parent),
                     '请使用独立私有目录')
        doc=dict(格式='巡检报告-1',范围='已绑定端只读检查',生成时间=_board_time().isoformat(),
                 版本依据=result['版本依据'],核对=dict(result),总表变化=result.get('总表变化') or _stable_delta(rows,None))
        result.update(_stable_save(out,doc))
    return result


def _stable_baseline(a,binding,rows,run):
    facts=_auto_observation(a.facts)
    _board_check(hashlib.sha256(a.sheet.read_bytes()).hexdigest()==facts['总表摘要'] and board_read(a.sheet)==rows,'基线变化')
    return dict(绑定轮次摘要=_fp([_auto_scope(binding),binding['工作空间'],run]),读取时间=facts['读取时间'],
                总表摘要=facts['总表摘要'],基线=_stable_prefix(rows),版本依据=_stable_source(getattr(a,'preflight',None)))


def _stable_auto(a,info):
    # Run only after auto_run has committed and closed its journal. Never retry a business action.
    run=info.get('运行号') if isinstance(info,dict) else None
    if (a.action not in ('tick','finish') or not run or info.get('重复结束')
            or (a.action=='finish' and not info.get('已结束'))):return info
    try:
        _board_check(re.fullmatch('[0-9a-f]{32}',run),'运行号不符')
        root,_=_collab_home(readonly=True)
        folder=root/'reports'
        folder.mkdir(mode=0o700,exist_ok=True)
        target=folder/run
        if a.action=='tick':
            _board_check(folder.resolve()==folder and not getattr(folder.lstat(),'st_file_attributes',0)&0x400,'目录异常')
            target.mkdir(mode=0o700)
        _board_check(target.resolve()==target and target.is_dir() and not any(
            getattr(d.lstat(),'st_file_attributes',0)&0x400 for d in (folder,target)),'目录异常')
        ident=_auto_identity(a,inspect_only=True)
        rows=board_read(a.sheet)
        facts=_auto_observation(a.facts)
        _board_check(hashlib.sha256(a.sheet.read_bytes()).hexdigest()==facts['总表摘要'],'快照变更')
        key=_fp([_auto_scope(ident),ident['工作空间'],run])
        start=_guard_path(target/'开始.json')
        if a.action=='tick':
            data=a.report_baseline
            _board_check(data['绑定轮次摘要']==key and data['总表摘要']==facts['总表摘要'],'基线变化')
            write(start,data)
            info.update(报告基线已存=True,版本依据=data['版本依据'])
        else:
            anchor=read(start) if start.exists() else {}
            if anchor:
                stored=_checkup_db(root,'automation.sqlite3',lambda con:con.execute(
                    'SELECT digest FROM run_reports WHERE scope=? AND lease=?',(_auto_scope(ident),run)).fetchone())
                _board_check(stored==(_fp(anchor),) and anchor['绑定轮次摘要']==key and
                             re.fullmatch('[0-9a-f]{64}',anchor['总表摘要']),'轮次或基线不符')
            opts=argparse.Namespace(**vars(a))
            opts.cadence=a.cadence or 'hourly'
            opts.offline=opts.guest=False
            opts.report_auto=True
            opts.report_out=opts.previous=None
            view=_checkup(opts)
            _board_check(view['总表摘要']==facts['总表摘要'] and rows==board_read(a.sheet),'快照变更')
            src=view['版本依据']
            prior=anchor.get('版本依据',{})
            same=bool(prior and all(prior[k]==src[k] for k in ('本机版本','脚本摘要','发行核对')))
            if prior and not same:src['预检核对']='首尾版本或脚本不同，须另核'
            if same and not a.preflight and '预检状态' in prior:
                if (prior['预检状态'] in ('updated','offline','held','local_newer','current','unavailable')
                    and re.fullmatch('[a-f0-9]{64}',prior['预检摘要'])
                    and all(re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}',v) for v in
                            [prior['预检前版本'],prior['远端版本'] or '0.0.0'])):
                    src.update({k:prior[k] for k in ('预检摘要','预检状态','预检前版本','远端版本')})
                    src['预检核对']='开工时原输出与安装一致，调用时间另核'
            doc=dict(格式='巡检报告-1',范围='本机收尾时点',生成时间=_board_time().isoformat(),
                     版本依据=src,核对=view,窗口核对=info.get('窗口核对'),采集效率=info.get('采集效率'),总表变化=_stable_delta(rows,anchor.get('基线')),
                     本轮=dict(运行号前缀=run[:10],已结束=True,暂停原因=info['原暂停原因'],
                              结束时间戳=info['结束时间戳'],首尾版本一致=same if anchor else None,
                              起始摘要=anchor.get('总表摘要'),客户端触发来源='未按运行标识关联，不能从技能运行号推定'))
            view['资料入库']=_depot_status(view,rows,doc['总表变化'])
            info['资料入库']=view['资料入库']
            info.update(_stable_save(target/'收尾',doc))
    except Exception:
        info['报告提醒']='本机报告或基线未生成，保留原操作结果。可另做只读核对，禁止重试写入或重复结束'
    return info


def _stable_demo():
    from datetime import timedelta
    now=_board_time()
    records=[]
    for i,kind in enumerate(('scheduled','scheduled','missed','scheduled','manual')):
        when=(now-timedelta(minutes=[125,65,55,5,2][i])).isoformat()
        row=dict(任务标识='示例计划',运行标识='演练'+str(i),runKind=kind,开始时间=when,结束时间=when,状态='成功')
        if i in (1,3):row.update(状态='失败',errorCode='automation-rate-limited')
        records.append(row)
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/'history.json'
        write(path,dict(读取时间=now.isoformat(),运行记录=records))
        history=_checkup_history(path,dict(任务标识列表=['示例计划'],周期分钟=60))
    # Row-count exercise only. Never construct a usable board, identity or receipt.
    rows=[{'演练':i} for i in range(52)]
    base=_stable_prefix(rows)
    for i in range(8):
        rows.append(dict(记录号='E'+_fp(['demo',i])[:32],类型='原件' if i==1 else '异常',
                         数据=json.dumps({'明细':[{'类别':'说明' if i==6 else '报错'}]})))
    delta=_stable_delta(rows,base)
    _board_check(delta['已核前缀'] and delta['新增行数']==8 and delta['分类行数']=={'原件':1,'异常':7}
                 and delta['新增记录'][1]['表格行号']==55 and delta['新增记录'][-1]['表格行号']==61
                 and not _stable_delta(rows[1:],base)['已核前缀'],'行号或前缀反例失败')
    _board_check(history['连续定时失败次数']==history['连续定时限流次数']==history['定时零时长失败次数']==2
                 and history['手动次数']==history['补跑次数']==1,'限流次序反例失败')
    view=dict(任务状态='执行中',总表数据行=len(rows),总表含表头行数=len(rows)+1,运行记录=history,
              本机巡检=dict(待回读事件=0,异常待回读包数=2,异常包总表已见数=1,异常包内容一致数=1,
                            异常包总表未见数=1,异常包同号冲突数=0))
    return dict(格式='巡检报告-1',范围='虚构演练，未连接客户端或团队总表',虚构示例=True,
                生成时间=now.isoformat(),版本依据=_stable_source(),核对=view,总表变化=delta)


def _stable_run(a):
    if a.action=='version':
        _board_check(not a.out,'版本核对不写目录')
        return _stable_source(a.preflight)
    _board_check(a.preflight is None and (a.action=='demo')==bool(a.out),'演练需独立新目录，自检不指定输出')
    doc=_stable_demo()
    result=dict(离线通过=True,虚构示例=True,行号范围=[54,61],新增行数=8,连续定时限流次数=2,总表已更改=False)
    if a.out:
        where=a.out.absolute()
        state=Path.home()/'.workbuddy'/'skill-state'/'low-altitude-policy'
        _board_check(not where.is_relative_to(state) and not where.is_relative_to(REF.parent),'请在安装与状态目录外演练')
        result.update(_stable_save(a.out,doc))
    return result
