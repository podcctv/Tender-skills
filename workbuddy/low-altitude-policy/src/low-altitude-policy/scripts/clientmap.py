"""Map observed client exports. Never query a client database or generate authorization."""
def _clientmap_parser(sub):
    p=sub.add_parser('clientmap',help='把已获授权的本机导出转换为只读核对输入')
    cmd=p.add_subparsers(dest='client_action',required=True)
    cmd.add_parser('selftest')
    cmd.add_parser('demo').add_argument('--out',type=Path,required=True)
    c=cmd.add_parser('convert')
    for k in ('workspace','sheet','facts','out','schedule','history'):
        c.add_argument('--'+k,type=Path,required=k not in ('schedule','history'))
    c.add_argument('--cadence',choices=('hourly','native','staggered'),default='hourly')


def _clientmap_get(row,keys,convert=None,required=False):
    _board_check(isinstance(row,dict),'导出记录应为对象')
    found=[]
    for key in keys.split():
        if key not in row or row[key] is None:continue
        value=convert(row[key]) if convert else row[key]
        _board_check(not found or (type(value) is type(found[0]) and value==found[0]),'同义字段冲突，请核对 '+keys.split()[0])
        found.append(value)
    _board_check(found or not required,'缺少实读字段 '+keys.split()[0])
    return found[0] if found else None


def _clientmap_nested(raw):
    def unique(pairs):
        out=dict(pairs)
        _board_check(len(out)==len(pairs),'嵌套 JSON 存在重复字段')
        return out
    if not isinstance(raw,str):return raw
    try:return json.loads(raw,object_pairs_hook=unique)
    except ValueError:raise ValueError('嵌套 JSON 格式错误或键重复') from None


def _clientmap_token(token):
    _board_check(present(token) and token==token.strip() and len(token)<=512
                 and not re.search(r'[\x00-\x1f]',token),'客户端标识无效')
    return token


def _clientmap_flag(value):
    _board_check(type(value) in (bool,int) and value in (0,1),'标志位须为真、假或数值 0/1')
    return bool(value)


def _clientmap_date(raw):
    # Epoch values carry their own UTC reference. Never assume a zone for a local timestamp.
    try:
        if type(raw) is int and raw>0 and len(str(raw)) in (10,13):
            return datetime.fromtimestamp(raw/1000 if raw>=10**12 else raw,timezone.utc)
        if isinstance(raw,str) and re.fullmatch(r'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)',raw):
            return _board_deadline(raw.replace('Z','+00:00'))
    except (ValueError,OverflowError,OSError):
        pass
    raise ValueError('日期须为含时区 ISO 秒时间或十位秒、十三位毫秒的整数')


def _clientmap_when(raw,now):
    stamp=_clientmap_get(raw,'读取时间 read_at observed_at',_clientmap_date,True)
    _board_check(-30<=(now-stamp).total_seconds()<=180,'原始读取时间超限，请重新读取，禁止重填时间')
    return stamp


def _clientmap_directory(row,work):
    # For local Windows paths accept only separator differences. No traversal or path guessing.
    expected=str(work)
    win=bool(re.match(r'^[a-zA-Z]:[\\/]',expected))
    def norm(s):
        _board_check(isinstance(s,str) and s and '\x00' not in s,'实际工作空间格式错误')
        if win:
            s=s.replace('/','\\')
            _board_check(re.match(r'^[a-zA-Z]:\\',s) and all(x and not x.endswith((' ','.')) and ':' not in x
                         for x in s[3:].split('\\')),'工作目录不明确')
        return s
    path=_clientmap_get(row,'工作空间 workspace cwd',norm)
    if 'cwds' in row and row['cwds'] is not None:
        values=_clientmap_nested(row['cwds'])
        _board_check(isinstance(values,list) and len(values)==1,'cwds 须有唯一工作目录')
        folder=norm(values[0])
        _board_check(path is None or path==folder,'工作空间与 cwds 冲突')
        path=folder
    _board_check(path is not None,'缺少实测工作空间')
    return expected if path==norm(expected) else path


def _clientmap_facts(raw,work,sha,now):
    when=_clientmap_when(raw,now)
    get=_clientmap_get
    target=_clientmap_directory(raw,work)
    _board_check(target==str(work),'事实工作空间不匹配')
    actual=get(raw,'总表摘要 sheet_sha256')
    _board_check(actual is None or actual==sha,'原始总表摘要不符')
    data=dict(工作空间=target,读取时间=when.isoformat(),总表摘要=sha)
    for keys in ('用户UID user_uid uid','表标识 table_id','子表标识 tab_id','空间标识 space_id',
                 '根目录标识 folder_id','类型 sheet_type','目标 target','节点 node',
                 '收件目录 inbox','收件目录标识 inbox_id','收件目录唯一 unique_inbox','完整 complete',
                 '可读 can_read','可追加 can_append','可投递 can_deliver','可归档 can_archive'):
        k=keys.split()[0]
        flag=k in ('收件目录唯一','完整','可读','可追加','可投递','可归档')
        v=get(raw,keys,_clientmap_flag if flag else None)
        if v is not None:
            _board_check(flag or isinstance(v,str),'事实字段类型错误')
            data[k]=v
    _board_check(all(present(data.get(k)) for k in ('用户UID','表标识','子表标识','空间标识','根目录标识','目标'))
                 and data.get('类型')=='在线CSV' and all(data.get(k) is True for k in ('完整','可读','可归档')),
                 '团队身份、类型、完整性或权限缺失')
    return data


def _clientmap_period(row):
    get=_clientmap_get
    minutes=get(row,'周期分钟 interval_minutes')
    anchor=get(row,'分钟锚点 minute_anchor')
    rule=get(row,'rrule recurrence_rule')
    if rule is not None:
        _board_check(isinstance(rule,str),'周期字段不支持')
        fields={}
        for expr in rule.upper().removeprefix('RRULE:').split(';'):
            key,sep,val=expr.partition('=')
            _board_check(sep and val and key not in fields and key in ('FREQ','INTERVAL','BYMINUTE'),
                         '规则包含重复或不支持的约束，无法核实实际周期')
            fields[key]=val
        freq=fields.get('FREQ')
        step=fields.get('INTERVAL','1')
        _board_check(freq in ('HOURLY','MINUTELY') and re.fullmatch('[1-9][0-9]{0,4}',step),'周期无效')
        actual=int(step)*(60 if freq=='HOURLY' else 1)
        _board_check(minutes is None or type(minutes) is int and minutes==actual,'实测周期冲突')
        minutes=actual
        if 'BYMINUTE' in fields:
            v=fields['BYMINUTE']
            _board_check(freq=='HOURLY' and re.fullmatch('[0-9]{1,2}',v)
                         and (anchor is None or count(anchor) and anchor==int(v)),'分钟锚点冲突')
            anchor=int(v)
    _board_check(count(minutes) and minutes>0 and (anchor is None or count(anchor) and anchor<60),'缺少周期或锚点无效')
    return minutes,anchor


def _clientmap_schedule(raw,work,now):
    get=_clientmap_get
    stamp=_clientmap_when(raw,now)
    jobs=get(raw,'任务 automations jobs',required=True)
    total=get(raw,'总条数 total')
    _board_check(isinstance(jobs,list) and get(raw,'清单完整 complete',_clientmap_flag) is True and
                 get(raw,'hasMore has_more',_clientmap_flag) is not True and
                 get(raw,'分页完整 pages_complete',_clientmap_flag) is not False and
                 (total is None or count(total) and total==len(jobs)),'计划清单不完整或原始总条数不符')
    seen=set()
    current=[]
    removed=0
    for row in jobs:
        key=get(row,'任务标识 id automation_id task_id',_clientmap_token,True)
        _board_check(key not in seen,'计划标识重复')
        seen.add(key)
        status=get(row,'status')
        deleted=get(row,'已删除 is_deleted deleted',_clientmap_flag)
        tomb=get(row,'deleted_at deletedAt')
        if tomb not in (None,'',0):
            _board_check(_clientmap_date(tomb)<=stamp,'删除时间不应晚于清单读取时间')
        gone=status=='DELETED' or tomb not in (None,'',0)
        _board_check(not (gone and deleted is False),'已删除记录的标识有冲突')
        if deleted or gone:
            removed+=1
            continue
        name=get(row,'名称 name',_clientmap_token,True)
        prompt=get(row,'提示词 prompt',required=True)
        _board_check(isinstance(prompt,str),'缺少原始提示词文本')
        enabled=get(row,'启用 enabled',_clientmap_flag)
        if status is not None:
            _board_check(status in ('ACTIVE','PAUSED') and (enabled is None or enabled is (status=='ACTIVE')),
                         '计划启用状态不明或冲突')
            enabled=status=='ACTIVE'
        _board_check(enabled is not None,'缺少计划启用状态')
        job=dict(任务标识=key,名称=name,提示词=prompt,启用=enabled)
        if '低空政策巡检-' in name+prompt or 'batch.py auto tick' in prompt:
            mode=get(row,'类型 execution_type execution_environment type',
                     lambda t:{'LOCAL':'本地','local':'本地'}.get(t,t),True)
            _board_check(mode in ('本地','CLOUD','cloud','云端'),'客户端计划类型未核')
            minutes,anchor=_clientmap_period(row)
            job.update(工作空间=_clientmap_directory(row,work),类型=mode,周期分钟=minutes)
            if anchor is not None:job['分钟锚点']=anchor
            nxt=get(row,'下一次运行时间 next_run_at nextRunAt',_clientmap_date)
            if nxt:job['下一次运行时间']=nxt.isoformat()
        current.append(job)
    n=sum(j['启用'] for j in current)
    return dict(读取时间=stamp.isoformat(),清单完整=True,任务=current),dict(
        清单原始数=len(jobs),现存数=len(current),启用数=n,暂停数=len(current)-n,已删除数=removed)


def _clientmap_run_record(row,ids,stamp):
    get=_clientmap_get
    job=get(row,'任务标识 automation_id task_id',_clientmap_token,True)
    _board_check(job in ids,'运行记录含无关计划，请只导出本组计划历史')
    run=get(row,'运行标识 run_id id',_clientmap_token,True)
    start=get(row,'开始时间 started_at start_at',_clientmap_date,True)
    finish=get(row,'结束时间 finished_at ended_at end_at',_clientmap_date)
    _board_check(start<=stamp and (not finish or start<=finish<=stamp),'运行时间与本次读取时间不符')
    item=dict(任务标识=job,运行标识=run,开始时间=start.isoformat())
    if finish:item['结束时间']=finish.isoformat()
    meta={} if row.get('metadata_json') in (None,'') else _clientmap_nested(row['metadata_json'])
    _board_check(isinstance(meta,dict),'运行元数据须为对象')
    sources=[_checkup_run_kind({key:r[key]}) for r in (row,meta)
             for key in ('runKind','触发来源') if r.get(key) is not None]
    _board_check(len(set(sources))<=1,'触发来源与元数据冲突')
    item['触发来源']=sources[0] if sources else '未知'
    states={'SUCCEEDED':'成功','SUCCESS':'成功','FAILED':'失败','FAILURE':'失败','CANCELED':'取消',
            'CANCELLED':'取消','RUNNING':'执行中','UNKNOWN':'未知'}
    state=get(row,'状态 status',lambda x:states.get(str(x).upper(),x))
    success=get(row,'success',_clientmap_flag)
    if state is None:
        state=('成功' if success else '失败') if success is not None and finish else '未知'
    _board_check(state in ('执行中','成功','失败','取消','未知')
                 and (state not in ('成功','失败','取消') or finish)
                 and not (state=='执行中' and finish)
                 and (success is None or (state=='成功')==success),'运行终态、结束时间或成功标志矛盾')
    item['状态']=state
    if state in ('成功','失败') and success is not None:item['success']=success
    error=row.get('error')
    extra=error.get('code') if isinstance(error,dict) else error if error in ('restart_interrupted','automation-rate-limited') else None
    codes=[value for value in [*(row.get(k) for k in ('错误码','错误代码','errorCode','error_code','reason_code')),extra]
           if value not in ('',None)]
    _board_check(all(isinstance(x,str) for x in codes) and len(set(codes))<=1,'运行原因码冲突')
    if codes:
        code=codes[0]
        item['errorCode']=code if code in ('restart_interrupted','automation-rate-limited') else '其他'
    _checkup_error_code(item,state)
    return item


def _clientmap_history(raw,ids,now):
    get=_clientmap_get
    stamp=_clientmap_when(raw,now)
    rows=get(raw,'运行记录 runs automation_runs',required=True)
    _board_check(isinstance(rows,list) and len(rows)<=10000,'运行记录过多或格式错误')
    total=get(raw,'总条数 total')
    result=dict(读取时间=stamp.isoformat(),运行记录=[])
    for key,alias in (('统计开始','since'),('统计结束','until')):
        value=get(raw,key+' '+alias,_clientmap_date)
        if value:result[key]=value.isoformat()
    seen={}
    for row in rows:
        item=_clientmap_run_record(row,ids,stamp)
        key=item['运行标识']
        if key in seen:
            _board_check(seen[key]==_fp(row),'同号运行记录原文冲突，禁止任选其一')
            continue
        seen[key]=_fp(row)
        result['运行记录'].append(item)
    if total is not None:
        _board_check(count(total),'总条数不是合法整数')
        result['总条数']=total
    more=get(raw,'hasMore has_more',_clientmap_flag)
    pages=get(raw,'分页完整 pages_complete',_clientmap_flag)
    result['清单完整']=(get(raw,'清单完整 complete',_clientmap_flag) is True and total==len(seen)
                         and (more is False or pages is True) and more is not True and pages is not False)
    if more is not None:result['hasMore']=more
    if pages is not None:result['分页完整']=pages
    stats=dict(历史原始数=len(rows),重复记录数=len(rows)-len(seen),去重后记录数=len(seen))
    for kind in ('定时','补跑','手动','未知'):
        part=[r for r in result['运行记录'] if r['触发来源']==kind]
        stats[kind]=dict(记录数=len(part),成功数=sum(r['状态']=='成功' for r in part),
                         失败数=sum(r['状态']=='失败' for r in part),
                         限流失败数=sum(r.get('errorCode')=='automation-rate-limited' and r['状态']=='失败' for r in part),
                         重启中断标记数=sum(r.get('errorCode')=='restart_interrupted' for r in part),
                         终态未知数=sum(r['状态']=='未知' for r in part))
    return result,stats


def _clientmap_demo(now):
    from datetime import timedelta
    stamp=now.isoformat()
    work=r'D:\演示 空间'
    sample=dict(id='virtual',name='低空政策巡检-示例',status='ACTIVE',cwds='["D:/演示 空间"]',
                type='LOCAL',prompt='保留原文  \n',rrule='FREQ=HOURLY;INTERVAL=1',
                next_run_at=(now+timedelta(minutes=15)).isoformat())
    j,plans=_clientmap_schedule(dict(read_at=stamp,complete=True,automations=[
        sample,dict(sample,id='virtual-old',deleted_at=stamp),dict(id='other',name='其他',status='PAUSED',prompt='示例')]),work,now)
    _board_check(j['任务'][0]['工作空间']==work and j['任务'][0]['提示词']==sample['prompt']
                 and plans['已删除数']==1 and plans['暂停数']==1,'计划适配自检失败')
    records=[]
    for i in range(9):
        time=(now-timedelta(minutes=550-i*60)).isoformat()
        kind='missed' if i in (1,5) else 'scheduled'
        item=dict(automation_id='virtual',id='r'+str(i),metadata_json=json.dumps({'runKind':kind}),
                  started_at=time,finished_at=time)
        if i in (0,4):item['reason_code']='restart_interrupted'
        elif i in (5,6,7):item.update(reason_code='automation-rate-limited',success=0)
        else:item['success']=1
        records.append(item)
    h,summary=_clientmap_history(dict(read_at=stamp,runs=records),['virtual'],now)
    _board_check(summary['定时']['记录数']==7 and summary['定时']['限流失败数']==2
                 and summary['补跑']['记录数']==2 and summary['补跑']['限流失败数']==1
                 and summary['定时']['重启中断标记数']==2 and h['运行记录'][-1]['状态']=='成功','运行适配自检失败')
    return dict(虚构示例=True,离线通过=True,计划=plans,历史=summary,允许写入=False)


def _clientmap_read(path):
    path=_guard_path(path)
    _board_check(path.is_file() and path.stat().st_size<=4194304,'客户端导出缺失或超过 4 MiB')
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    try:raw=read(path)
    except (ValueError,RecursionError):raise ValueError('原始导出须为 UTF-8 JSON，禁止重复键') from None
    _board_check(isinstance(raw,dict) and before==hashlib.sha256(path.read_bytes()).hexdigest(),'读取期间原始导出发生变化')
    return raw,before


def _clientmap_convert(a,tmp):
    _board_check(not a.history or a.schedule,'历史记录须配套实际计划清单')
    now=_board_time()
    sheet=_guard_path(a.sheet)
    sha=hashlib.sha256(sheet.read_bytes()).hexdigest()
    board_read(sheet)
    inputs={k:_clientmap_read(getattr(a,k)) for k in ('facts','schedule','history') if getattr(a,k)}
    f=tmp/'F.json'
    write(f,_clientmap_facts(inputs['facts'][0],a.workspace,sha,now))
    ident=_auto_identity(argparse.Namespace(workspace=a.workspace,sheet=sheet,facts=f),inspect_only=True)
    result=dict(虚构示例=False,原始导出摘要={k:h for k,(_,h) in inputs.items()},总表摘要=sha,允许写入=False,
                本机绑定已核=True,总表已更改=False,计划核对='未提供清单',历史核对='未提供记录')
    if a.schedule:
        j=tmp/'J.json'
        data,result['计划']=_clientmap_schedule(inputs['schedule'][0],a.workspace,now)
        write(j,data)
        checks=_checkup_schedule_diff(data,ident,a.cadence)
        result['计划核对']=checks
        try:
            plan=_schedule_result(argparse.Namespace(action='scheduled',cadence=a.cadence,schedule=j),ident)
        except ValueError:
            result['提示']='未核实计划，复查完整性、周期、原提示词及下次触发时间。禁止据此恢复或创建计划'
        else:
            _board_check(not checks['差异列表'],'计划差异须独立核实')
            checks['已核实']=True
            if a.history:
                h=tmp/'H.json'
                data,result['历史']=_clientmap_history(inputs['history'][0],plan['任务标识列表'],now)
                write(h,data)
                result['历史核对']=_checkup_history(h,plan)
        if not checks['已核实']:
            paused=_depot_paused(data,ident,a.cadence,checks)
            if paused:
                result.update(计划暂停=True,提示='原计划已暂停，历史记录只供核对，不恢复、不重建、不据此开工')
                if a.history:
                    h=tmp/'H.json'
                    history,result['历史']=_clientmap_history(inputs['history'][0],paused['任务标识列表'],now)
                    write(h,history)
                    result['历史核对']=_checkup_history(h,paused)
            elif a.history:result['历史核对']='计划不匹配，未生成 H'
    for k,(_,digest) in inputs.items():
        _board_check(_clientmap_read(getattr(a,k))[1]==digest,'原始导出在适配过程中发生变化')
    _board_check(hashlib.sha256(sheet.read_bytes()).hexdigest()==sha,'总表快照在适配过程中发生变化')
    result['生成文件']=[p.name for p in sorted(tmp.glob('*.json'))]
    for name in result['生成文件']:_auto_observation(tmp/name)
    return result


def _clientmap_run(a):
    if a.client_action=='selftest':return _clientmap_demo(_board_time())
    out=a.out.absolute()
    blocked=Path.home()/'.workbuddy'/'skill-state'/'low-altitude-policy'
    _board_check(out.parent.is_dir() and out.parent.resolve()==out.parent and not out.is_relative_to(REF.parent)
                 and not out.is_relative_to(blocked) and not os.path.lexists(out),'请使用安装和状态目录外的新私有子目录')
    try:
        with tempfile.TemporaryDirectory(dir=out.parent,prefix='clientmap-') as private:
            tmp=Path(private)/'result'
            tmp.mkdir(mode=0o700)
            data=_clientmap_demo(_board_time()) if a.client_action=='demo' else _clientmap_convert(a,tmp)
            write(tmp/'适配核对.json',data)
            out.mkdir(mode=0o700)
            try:
                for item in tmp.iterdir():item.rename(out/item.name)
            except Exception:
                for name in ('F.json','J.json','H.json','适配核对.json'):(out/name).unlink(missing_ok=True)
                out.rmdir()
                raise
        return data
    except (TypeError,KeyError,AttributeError,OverflowError,RecursionError,OSError) as e:
        raise ValueError('客户侧输入或输出目录异常，请核对原件与权限。'+type(e).__name__) from None
