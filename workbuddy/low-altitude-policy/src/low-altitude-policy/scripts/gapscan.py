# Read-only attribution of evidence gaps. Bundled into batch.py by tools/release.py.
def _gap_parser(sub):
    parser=sub.add_parser('gapscan',help='只读复核批次，提取补查组与待定位事项')
    modes=parser.add_subparsers(dest='gap_action',required=True)
    scan=modes.add_parser('review')
    scan.add_argument('folders',type=Path,nargs='+')
    for cmd in (scan,modes.add_parser('demo')):
        cmd.add_argument('--out',type=Path,required=True)


def _gap_id(key):
    # A local identifier may be pasted from another system. Avoid forwarding free-form fields.
    return key if isinstance(key,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,48}',key) else 'ID-'+digest(key)


def _gap_inputs(folder):
    """Pin source tables and journals, never create the state folder or touch mutable views."""
    watched=('plan.json','results.json','栏目任务.json','续查/任务进度.json','续查/团队查重.json','续查/团队归档.json')
    for p in (folder,folder/'续查'):
        if p.is_symlink() or p.exists() and (not p.is_dir() or getattr(p.lstat(),'st_file_attributes',0)&0x400):
            raise ValueError('批次或续查目录含链接或类型异常')
    return {n:file_facts(folder,n)['摘要值'] for n in watched if _guard_path(folder/n).exists()}


def _gap_journal(folder,scope,report,inputs):
    """Only the authoritative visit journal supports deferring exhausted routes."""
    pause=set()
    columns=load_channels(folder,scope['范围号'],{t['任务号'] for t in scope['地区与检索组']})
    frozen={k:digest({f:v for f,v in c.items() if f not in ('证据','备注','实际检索词')}) for k,c in columns.items()}
    history={}
    if '续查/任务进度.json' in inputs:
        try:
            _,last=check_baseline(folder,scope)
            history=last['尝试记录']
            if last['快照号']!=digest([report,frozen,history]):
                pause.add('断点快照与重算不符')
            for key,visits in history.items():
                for item in visits:
                    source={k:v for k,v in item.items() if k not in ('记录号','登记时间')}
                    if not (item['编号']==key and digest(source)==item['记录号']
                            and file_facts(folder,item['证据'])['摘要值']==item['摘要值']):
                        pause.add('尝试证据变化')
        except (KeyError,TypeError,AttributeError,ValueError,OSError):
            pause.add('断点或历史证据待核')
            history={}
    return columns,history,digest([report,frozen,history]),pause


def _gap_reason(job):
    table=job['类别']
    text=' '.join(job['原因'])
    if table=='检索日志':
        result=set()
        if job.get('原状态')=='未查':result.add('未查')
        elif job.get('原状态') in (None,''):result.add('日志空白')
        elif job.get('原状态') not in ('已查','零结果'):result.add('部分或受阻')
        if '错配' in text:result.add('检索归属异常')
        if '栏目' in text or '末页' in text:result.add('分页证据待核')
        if '候选' in text or '去向' in text:result.add('候选去向待核')
        return result or {'检索日志待核'}
    if table=='文件版本':
        result=set()
        if '附件' in text:result.add('附件清单待核')
        if any(word in text for word in ('原件','正文','SHA-256','不符','字节','页面')):result.add('原件待核')
        if any(word in text for word in ('效力','施行','期限','状态','现行')):result.add('效力待核')
        return result or {'文件版本待核'}
    return {table+'待核'}


def _gap_objects(rows):
    """Share an object check, never discard the distinct verification points that depend on it."""
    index={}
    for row in rows:
        if not row['对象']:continue
        for name in row['对象']:
            # Local IDs are not universal identifiers. Keep conflicting snapshots apart.
            key=(row['诊断号'],name)
            item=index.setdefault(key,dict(诊断号=row['诊断号'],对象=name,缺口号=set(),检索组=set(),地区=set(),暂缓=False))
            item['缺口号'].add(row['缺口号'])
            item['检索组'].add(row['检索组'])
            item['地区'].add(row['地区'])
            if row['暂缓']:item['暂缓']=True
    objects=[]
    for key,o in sorted(index.items()):
        for field in ('缺口号','检索组','地区'):o[field]=sorted(o[field])
        o['复验点数']=len(o['缺口号'])
        o['处理']='先核冲突或暂停依据' if o['暂缓'] else '同一对象只补一次，各组分别复验'
        objects.append(o)
    return objects


def _gap_scan(folder):
    """Recompute local open groups using original IDs and page dispositions, never inferred geography."""
    folder=Path(folder)
    inputs=_gap_inputs(folder)
    scope=read(folder/'plan.json')
    data=read(folder/'results.json')
    start,end=iso(scope['开始']),iso(scope['基准日'])
    if not start or not end or start>end:raise ValueError('输入批次时间窗错误')
    report=audit(scope,data,folder)
    columns,history,marker,pause=_gap_journal(folder,scope,report,inputs)
    tasks={t['任务号']:t for t in scope['地区与检索组']}
    idx={name:{r.get(cols.split()[0]):r for r in data[name] if present(r.get(cols.split()[0]))}
         for name,cols in FIELDS.items()}
    refs={'版本':set(idx['文件版本']),'缺口':set(idx['复核队列'])}
    area_groups=set()
    detail={}
    for task,t in tasks.items():
        area=_region_path(t['地区'])
        group=t['检索组']
        if (not present(area) or len(area)>140 or re.search(r'[\x00-\x1f\\:;@=+<>?#%]',area)
                or any(x in ('','.','..') for x in area.split('/')) or group not in _GROUP_SIGNALS
                or (area,group) in area_groups):
            raise ValueError('地区或检索组异常或重复，保留原计划核对')
        area_groups.add((area,group))
        key=[area,group,scope['开始'],scope['基准日']]
        detail[task]=dict(范围号=scope['范围号'],快照号=marker,地区=area,检索组=group,开始=scope['开始'],
                          基准日=scope['基准日'],任务号=_gap_id(task),缺口号='G'+digest(key),
                          演练=data.get('演练') is True,原因=set(),暂缓=set(),对象=set())
    pending=[]
    def hold(table,ident,reasons):
        pending.append(dict(范围号=scope['范围号'],类别=table,对象=_gap_id(ident),原因=sorted(reasons)))
    links={}
    checked={}
    for sid,child in columns.items():
        k=child['任务号']
        if sid in report['待核栏目']:continue
        doc=channel_record(folder,tasks[k],child,refs)
        checked[sid]=digest(doc)
        # Older audit accepts unpinned pages. Do not use them to retire a dispatch unit.
        if any('快照摘要' not in p for p in doc['页次记录']):
            detail[k]['原因'].add('分页快照缺摘要')
            detail[k]['暂缓'].add('须对照原始快照')
        for decision in doc['去向'].values():
            kind,target=re.split('[:：]',decision,maxsplit=1)
            if kind in refs:links.setdefault((kind,target.strip()),set()).add(k)
    if inputs!=_gap_inputs(folder):raise ValueError('诊断中批次已变化，请在稳定副本上重试')

    def located(table,key):
        if table=='检索日志':return {key} if key in tasks else set()
        if table=='复核队列':return links.get(('缺口',key),set())
        if table=='文件版本':return links.get(('版本',key),set())
        row=idx.get(table,{}).get(key,{})
        if table=='引用关系':
            return set().union(*(links.get(('版本',row.get(tag)),set()) for tag in ('起点版本','终点版本')))
        if table not in ('附件','条款'):
            row=idx['条款'].get(row.get('条款号'),{})
        return links.get(('版本',row.get('版本号')),set())

    for job in report['待办']:
        key,table=job['对象'],job['类别']
        entries=located(table,key)
        reasons=_gap_reason(job)
        if not entries:hold(table,key,reasons)
        if any('主键重复' in issue for issue in job['原因']):pause.add('存在重复主键')
        held=not pause and _held_visits(folder,dict(job),history.get(job['编号'],[]))
        for k in entries:
            item=detail[k]
            item['原因'].update(reasons)
            if held:item['暂缓'].add('两路受限待复核')
            if table=='检索日志':
                if '检索归属异常' in reasons:item['暂缓'].add('核对任务归属')
                row=idx['检索日志'].get(k,{})
                if row.get('状态')!='未查' and row.get('末页确认') is not True:
                    item['原因'].add('未确认末页或时间边界')
                if present(row.get('失败原因')):item['原因'].add('检索异常')
            else:item['对象'].add(table+':'+_gap_id(key))

    # A local release permission is neither a remote receipt nor a reason to fetch the file again.
    archives=Counter()
    for table in ('文件版本','附件'):
        for key,row in idx[table].items():
            if row.get('公开归档') is not True:
                archives['许可待核']+=1
                hold('归档许可',table+'-'+key,{'公开归档未确认，仅核授权'})
    for name in ('续查/团队查重.json','续查/团队归档.json'):
        if name not in inputs:continue
        state=read(folder/name)
        if state.get('范围号')!=scope['范围号'] or state.get('格式')!='policy-1.2':
            pause.add('协作清单范围异常')
            continue
        keys=('未入索引','上传恢复') if '查重' in name else ('待核上传','跳过')
        for key in keys:
            rows=state.get(key)
            if not isinstance(rows,list):pause.add('协作清单不全')
            elif rows:
                archives[key]+=len(rows)
                if key in ('未入索引','上传恢复'):pause.add('归档须先对账')
                hold('归档核对',digest([scope['范围号'],key]),{key+' '+str(len(rows))+' 件，重查团队库'})
    if inputs!=_gap_inputs(folder):raise ValueError('诊断中批次已变化，请在稳定副本上重试')
    revision=digest([inputs,marker,checked,sorted(pause)])
    for item in detail.values():
        item['暂缓'].update(pause)
        item['诊断号']=revision
        for label in ('原因','暂缓','对象'):item[label]=sorted(item[label])
        item['已完成']=not item['原因'] and not item['暂缓']
        item['可补发']=bool(item['原因']) and not item['暂缓']
    return dict(范围号=scope['范围号'],快照号=marker,诊断号=revision,明细=list(detail.values()),
                待定位=pending,归档提示=dict(archives),已读断点='续查/任务进度.json' in inputs)


def _gap_merge(folders):
    """Deduplicate byte-identical snapshots. Different copies cannot overrule one another by order."""
    all_scans={}
    count_in=0
    for folder in folders:
        scan=_gap_scan(folder)
        all_scans[scan['诊断号']]=scan
        count_in+=1
    if not count_in:raise ValueError('须至少提供一个真实批次目录')
    groups={}
    other=[]
    sources=[]
    for rev,scan in sorted(all_scans.items()):
        sources.append({k:v for k,v in scan.items() if k not in ('明细','待定位')})
        for entry in scan['待定位']:other.append(dict(entry,诊断号=rev))
        for item in scan['明细']:
            key=tuple(item[t] for t in ('地区','检索组','开始','基准日'))
            groups.setdefault(key,[]).append(item)
    rows=[]
    for key,items in sorted(groups.items()):
        row=dict(items[0])
        row['来源诊断号']=[i['诊断号'] for i in items]
        if len(items)>1:
            row.update(已完成=False,可补发=False,演练=any(i['演练'] for i in items))
            for label in ('原因','暂缓','对象'):
                row[label]=sorted(set().union(*(i[label] for i in items)))
            row['暂缓'].append('同窗多份批次，核对原任务头与快照')
        rows.append(row)
    objects=_gap_objects([dict(item,暂缓=bool(item['暂缓']) or len(items)>1)
                          for items in groups.values() for item in items])
    return dict(明细=rows,待定位=other,对象补查=objects,定位对象数=len(objects),
                复验点数=sum(o['复验点数'] for o in objects),
                输入批次=count_in,重复批次=count_in-len(sources),来源=sources,
                诊断号=digest(sorted(all_scans)),组合数=len(rows),排除组数=sum(i['已完成'] for i in rows),
                可补发组数=sum(i['可补发'] for i in rows),暂缓组数=sum(bool(i['暂缓']) for i in rows),
                待定位数=len(other),已发布=0,允许自动验收=False)


def _gap_demo(folder):
    """Explicit synthetic evidence. The geography only enables end-to-end scheduling checks."""
    folder=Path(folder)
    plan(argparse.Namespace(region=['浙江省/绍兴市'],group=['Q-B02','Q-C01'],exact_region=True,
                            start='2024-01-01',as_of='2026-12-31',mode='topic',topic='低空经济',out=folder))
    scope=read(folder/'plan.json')
    data=read(folder/'results.json')
    data['演练']=True
    url='https://example.org/gap-demo/'
    data['检索日志'][1].update(状态='部分',失败原因='演练翻页取证受阻')
    data['文件版本']=[dict(版本号='V1',文件号='D1',地区='浙江省/绍兴市',标题='虚构演练材料',制发机关='虚构机关',
                         文种='意见',原件定位='第一段',原文链接=url,原件路径='V1.txt',正文='完整',应取附件数=1,
                         状态='历史',效力依据='演练标签',公开归档=True)]
    (folder/'V1.txt').write_text('虚构演练文件，禁止入库。',encoding='utf-8')
    data['文件版本'][0]['摘要值']=file_facts(folder,'V1.txt')['摘要值']
    data['附件']=[dict(附件号='A1',版本号='V1',名称='虚构附表',角色='附表',状态='待核',公开归档=True)]
    data['条款']=[dict(条款号='C1',版本号='V1',位置='第一段',原文短摘='虚构演练文件')]
    cols=[]
    for idx,terms in ((0,'绍兴市 实施意见'),(3,'绍兴市 规范性文件清理')):
        row=data['检索日志'][idx]
        count_hit=int(idx==0)
        sid='D'+str(idx)
        page=sid+'.txt'
        (folder/page).write_text('合成末页 '+sid,encoding='utf-8')
        row.update(状态='已查' if count_hit else '零结果',入口=url+sid,实际检索词=terms,证据=sid+'.json',
                   候选数=count_hit,已处置数=count_hit,末页确认=True)
        key=dict(任务号=row['任务号'],子任务号=sid)
        cols.append(dict(**key,机关='演练机关',栏目='虚构文件',网址=row['入口'],文种='意见',起始=scope['开始'],
                         截止=scope['基准日'],适用理由='虚构演练',证据=row['证据']))
        page_info=dict(页码=1,网址=row['入口'],时间='2026-12-31T09:00:00+08:00',快照=page,
                       快照摘要=file_facts(folder,page)['摘要值'],结果ID=['X'] if count_hit else [],下一页=False)
        write(folder/row['证据'],dict(**key,实际检索词=terms,页次记录=[page_info],结束方式='末页',
                                      结束依据='虚构单页',去向={'X':'版本:V1'} if count_hit else {}))
    for file,obj in [('results.json',data),('栏目任务.json',dict(范围号=scope['范围号'],子任务=cols))]:
        (folder/file).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
    return folder


def _gap_run(a):
    if a.gap_action=='demo':
        a.out.mkdir(parents=True,exist_ok=False)
        folders=[_gap_demo(a.out/'sample')]
        result=_gap_merge(folders)
    else:
        if any(a.out.resolve().is_relative_to(p.resolve()) for p in a.folders):
            raise ValueError('须在输入批次外新建输出目录')
        result=_gap_merge(a.folders)
        a.out.mkdir(parents=True,exist_ok=False)
    write(a.out/'缺口诊断.json',result)
    for name,fields,key in [('缺口明细','地区 检索组 开始 基准日 缺口号 已完成 可补发 原因 暂缓 对象 来源诊断号 演练','明细'),
                            ('对象补查','诊断号 对象 复验点数 地区 检索组 缺口号 暂缓 处理','对象补查'),
                            ('待定位','范围号 诊断号 类别 对象 原因','待定位')]:
        cols=fields.split()
        _catalog_csv(a.out/(name+'.csv'),cols,(['、'.join(row[k]) if isinstance(row[k],list) else row[k]
                                               for k in cols] for row in result[key]))
    return {**{k:v for k,v in result.items() if k not in ('明细','待定位','来源','对象补查')},
            '演练':any(row['演练'] for row in result['明细']),
            '说明':'仅按本地复核排除已齐组合。暂缓和未定位事项保留核对，不代表线上归档或通过验收。'}


def _gap_web_advice(recovery,files,paths,by_sha):
    """Diagnose pre-zip HTML tickets without reading private tickets, asserting a receipt or changing state."""
    result=[]
    # Inputs are already byte-checked by _team_readback and _upload_resume. Recheck the
    # join between original paths and web nodes without treating a same-name file as a receipt.
    aliases={}
    identities=Counter()
    for uid,obj in files.items():
        aliases.setdefault(obj['远端路径'].casefold(),[]).append((uid,obj))
        identities[obj['文件标识']]+=1
    def sha(value):
        return isinstance(value,str) and bool(re.fullmatch('[0-9a-f]{64}',value))
    for r in recovery:
        original=r['远端路径']
        state=r['状态']
        if not original.endswith(('.htm','.html')) or state in ('可核销','已核待登记'):continue
        key=r.get('原摘要')
        old,current=r['旧归档路径'],r['新归档路径']
        routes=_web_aliases(r)
        matches=[pair for route in routes for pair in aliases.get(route,[])]
        missing=[]
        if (state=='凭证待核' or not re.fullmatch('[a-f0-9]{32}',str(r.get('原运行号') or ''))
                or r.get('上传阶段')!='sending'):
            missing.append('缺本机原发送票据或发送阶段不符')
        if (not sha(key) or key!=r.get('摘要值') or key!=r.get('上传键')
                or not count(r.get('原大小')) or r['原大小']<=0):
            missing.append('原摘要、上传键或原字节数不符')
        body=r.get('原正文候选',[])
        if body:
            if r.get('角色缺项'):missing.append(r['角色缺项'])
            if (not r.get('角色映射') or original not in body or original!=r.get('历史发送路径')):
                missing.append('历史正文与当前附件缺少唯一对应依据')
        elif original not in (old,current):missing.append('原票据路径不在既有两种布局')
        retired=(r.get('已核撤下') is True and state=='网页已隔离待封装登记'
                 and (r.get('角色映射') or {}).get('格式')=='body-to-attachments-2')
        if not matches and retired:pass
        elif not matches:missing.append('未见原路径或仅去扩展名的网页节点')
        elif len(matches)!=1:missing.append('新旧路径或去扩展名位置有多个节点')
        else:
            uid,node=matches[0]
            path=node['远端路径']
            if (not present(uid) or uid!=node.get('文件标识') or identities[uid]!=1):
                missing.append('唯一文件标识待核')
            if path not in (original,original.rsplit('.',1)[0]) or (paths & routes)!={path.casefold()}:
                missing.append('原路径、旧目录与新目录占用情况冲突')
            if node.get('节点类型')!='网页':missing.append('同路径实物并非已识别的网页节点')
            if (node.get('已核') is not True or not sha(node.get('摘要值'))
                    or not count(node.get('大小')) or node['大小']<=0
                    or not str(node.get('回读路径','')).replace('\\','/').startswith('logs/')):
                missing.append('须独立导出网页核对字节和摘要')
            if node.get('摘要值')==key:missing.append('导出物与原摘要相同，不能按派生件隔离')
        todo=[]
        isolated=state=='网页已隔离待封装登记'
        remote=by_sha.get(key,[])
        if remote and not isolated:missing.append('已存在同摘要原件或封装，先核索引')
        if r.get('已隔离缺席') and not matches:
            code='WEB_ISOLATION_MISSING'
            label='已隔离网页未见，删除原因须由负责人核实'
            step='保留原票。核实权限和完整目录，仅负责人明确已自行删除时按单件撤下流程先执行 verify-retired'
        elif missing:
            if (not matches and not remote) or state=='凭证待核' or missing[0].startswith('缺本机'):
                code='WEB_RECEIPT_MISSING'
                step='查原发送票据、原上传响应与平台活动。原件和记录保持原状，禁止重传或释放票据'
            else:
                code='WEB_PATH_CONFLICT'
                step='对照原票路径核对新旧目录、完整文件标识和导出类型，冲突未清前不移动、不重传'
            label='网页凭据待查' if code=='WEB_RECEIPT_MISSING' else '网页归档存在冲突'
        elif isolated:
            code='WEB_PACKAGE_PENDING'
            label='已核负责人撤下，仅续办合页封装' if retired else '已隔离网页，仍需核对无损封装及原件索引'
            step=('查封装票据，依原回执核销并复核登记，禁止重复上传' if remote else
                  '重新查重确认其余冲突已清，按原任务核对 HTML 无损封装、双摘要及索引')
        else:
            code='WEB_CONVERSION_CHECK'
            label='网页转换候选，须独立核实平台回执和当前任务轮次'
            todo=['本人原轮、当前执行头及本轮开工许可','原上传响应或平台活动记录含完整节点标识，最多 4 MiB',
                  '原回执、网页导出件和原件分别核对摘要','上传者、原传输已结束及自动转换事实',
                  '180 秒内重新读取完整目录、总表及转换凭据']
            step='先查原始平台回包或活动记录。各项有据核实后，用原发送运行号和本轮任务头办理单件 isolate'
        if (r.get('角色映射') or {}).get('格式')=='body-to-attachments-2' and code=='WEB_CONVERSION_CHECK':
            todo.extend(['逐项核对同版共享网页的原始附件序号、名称、定位、完整性及公开许可',
                         '保留完整上传日志，核对同一条记录中的原暂存路径、节点、请求号、成功状态及原大小',
                         '核实共享载体已核与内嵌清单摘要，先按原发送凭据执行 verify-web'])
            step='核对共享页面和完整原始回执。保持各附件独立，先 PDF 后一份合页 ZIP，禁止将网页计为独立附件原件'
        elif body and code=='WEB_CONVERSION_CHECK':
            todo.extend(['核对旧正文转为同版 PDF 的 HTML 附件，须明确原始附件序号和名称',
                         '独立上传 JSON 内同条记录的完整节点、请求号、uploaded 状态、原字节及本批正文暂存路径'])
            step='先核历史正文暂存件与独立原回执，使用原正文路径和原发送运行号，不改变当前 PDF 及附件'
        if len(body)==2:current,old=body
        result.append(dict(原摘要=key if sha(key) else '',建议代码=code,分类=label,缺项=missing,待核=todo,下一步=step,
                           候选数=len(matches),原路径布局='旧目录' if original==old else '国家目录' if original==current else '待核',
                           允许上传=False,允许自动隔离=False,允许自动核销=False))
    return result


def _gap_receipt(folder,rel,uid,stage,size,expected_sha):
    """Bind one unique transfer in the byte-for-byte original artifact-library log."""
    def require(ok):
        if not ok:raise ValueError
    def unique(items):
        out={}
        for key,value in items:
            require(key not in out)
            out[key]=value
        return out
    def reject(_):
        raise ValueError
    def path_key(s):
        # Compare exact spellings, never normpath, resolve, decode URLs or match a suffix.
        require(isinstance(s,str))
        return os.path.normcase(s.replace('\\','/'))
    try:
        require(present(uid) and uid==uid.strip() and type(size) is int and size>0)
        proof=_readback_log(folder,rel)
        require(proof['摘要值']==expected_sha and proof['大小']<=4194304)
        with (folder/proof['路径']).open('rb') as stream:
            raw=stream.read(4194305)
        require(len(raw)==proof['大小'] and hashlib.sha256(raw).hexdigest()==expected_sha)
        data=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique,parse_constant=reject)
        local=file_facts(folder,stage)
        require(local['路径'].startswith('续查/待上传/') and local['大小']==size)
        paths={path_key(local['路径']),path_key(str(folder.resolve()/local['路径']))}
        keys=('path','filePath','localPath','sourcePath','artifactPath','localFilePath','fullPath','absolutePath')
        # Each record supplies its own fields. Only an actual mapping key may supply
        # a path, never a path field in an ancestor or a neighboring record.
        records=[]
        def collect(obj,mapped=()):
            start=len(records)
            if isinstance(obj,list):
                counts=[collect(item,mapped) for item in obj]
                if any(counts):require(all(counts))
            elif isinstance(obj,dict):
                fields=tuple(obj[k] for k in keys if k in obj)
                if (fields or 'nodeId' in obj or 'requestId' in obj or obj.get('status')=='uploaded'
                        or mapped and ('status' in obj or 'size' in obj)):
                    records.append((obj,mapped+fields))
                for key,val in obj.items():
                    if isinstance(val,(dict,list)):
                        if '/' in key or '\\' in key:
                            count=collect(val,(key,))
                            if path_key(key) in paths:require(count==1)
                        else:
                            # A mapping key binds its value, not a nested field of that value.
                            collect(val)
            return len(records)-start
        collect(data)
        matches=[]
        requests=[]
        for obj,names in records:
            node,req=obj.get('nodeId'),obj.get('requestId')
            if present(req):requests.append(req.strip())
            labels=[path_key(name) for name in names]
            if node==uid or any(label in paths for label in labels):
                require(node==uid and present(req) and obj.get('status')=='uploaded'
                        and type(obj.get('size')) is int and obj['size']==size
                        and labels and all(label in paths for label in labels))
                matches.append(req.strip())
            else:
                # Failed or incomplete unrelated transfers may lack size/status.
                # Require a separate path or two independent identifiers.
                require(not isinstance(node,str) or node.strip()!=uid)
                # A malformed spelling can block a match but never establish one.
                require(not any(os.path.normpath(label.strip()) in paths for label in labels))
                independent=any(os.path.dirname(label) and os.path.basename(label) for label in labels)
                require(independent or (present(node) and present(req)))
        require(len(matches)==1 and requests.count(matches[0])==1)
        return True
    except (AttributeError,KeyError,OSError,RuntimeError,TypeError,ValueError,OverflowError):
        raise ValueError('原上传记录须唯一匹配节点、请求标识、已上传状态、原大小和本批暂存路径，请核原始回执') from None
