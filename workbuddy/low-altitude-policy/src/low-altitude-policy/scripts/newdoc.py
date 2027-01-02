"""Origin-bound supplements to the frozen owner manifest. No remote side effects."""


def _newdoc_policy(n,hosts):
    check=_board_check
    check(type(n) is int and 0<=n<=20,'新件上限应为 0 至 20 的整数')
    check(isinstance(hosts,list) and len(set(hosts))==len(hosts)<=16 and bool(n)==bool(hosts),
          '新件额度与唯一的来源主机须同时指定，默认均关闭')
    for host in hosts:
        check(isinstance(host,str) and len(host)<=253 and re.fullmatch(
            r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+gov\.cn',host),
            '来源须为小写完整政务主机名，不接受通配符、网址或端口')
    return dict(新件上限=n,来源主机=sorted(hosts))


def _newdoc_event(entry):
    # The original observation is pinned independently of the fields that next_batch derives.
    return _fp({k:v for k,v in entry.items() if k not in
                ('记录号','登记时间','依据号','新件凭据','新件指令','新件版本')})


def _newdoc_load(folder,entry):
    root,_=_collab_home(readonly=True)
    seal=entry['新件凭据']
    _board_check(re.fullmatch('[0-9a-f]{64}',seal),'新件凭据号异常')
    doc=read(_evidencecare_path(root/('newdoc-'+seal+'.json')))
    _board_check(_fp(doc)==seal and doc['指令']==entry['新件指令'] and
                 doc['采集号']==entry['采集号'] and doc['观察']==_newdoc_event(entry) and
                 doc['范围号']==_evidencecare_scope(folder) and
                 doc.get('版本',{}).get('版本号','')==entry['新件版本'] and
                 digest({k:v for k,v in entry.items() if k not in ('记录号','登记时间')})==entry['记录号'],
                 '新件凭据与已登记尝试不符，请核实原始现场')
    return doc


def _newdoc_expand(folder,job,order,m,seal):
    """Only an observation committed into the durable visit journal can add an item."""
    check=_board_check
    history=read(_guard_path(folder/'续查'/'任务进度.json'))['尝试记录']
    added=[];notes=[];seen=set();issues={}
    for key,visits in history.items():
        for ix,entry in enumerate(visits):
            if entry.get('新件指令')!=order['记录号']:continue
            check(key in m['起始次数'] and ix>=m['起始次数'][key] and key==entry['编号']
                  and entry['采集号'] not in seen,'新件尝试越界或重复')
            seen.add(entry['采集号'])
            doc=_newdoc_load(folder,entry)
            check(doc['批准']==seal and doc['归属']==m['归属'],'新件批准范围不一致')
            note=dict(编号=key,尝试记录号=entry['记录号'],状态=doc['状态'],代码=doc['代码'],
                      版本号=entry['新件版本'],摘要前缀=doc.get('版本',{}).get('摘要值','')[:12])
            notes.append(note)
            if doc['状态']=='隔离':
                # Same command, group, page bytes, review and error = one alert. Keep every visit in the journal.
                group=key[5:]
                ident=_fp([group,entry['摘要值'],doc['对照'],doc['代码']])
                issues[ident]=dict(版本号=group+'-'+ident[:16],代码=doc['代码'],原因='新发现未通过核验，保留原件待核')
            if doc['状态']=='已核待归档':
                added.append(dict(次序=doc['次序'],条目=doc,尝试=entry))
    added.sort(key=lambda x:x['次序'])
    check(len(added)<=m['新件上限'] and [v['次序'] for v in added]==list(range(1,len(added)+1)),
          '新件累计数异常或跨轮凭据缺失')
    pins=m['清单']+[d['条目']['锁定'] for d in added]
    check(all(len({p[k] for p in pins})==len(pins) for k in ('版本号','政策键','摘要值')),'动态清单重复')
    return dict(m,清单=pins,隔离=m['隔离']+list(issues.values()),原清单号=seal,新件明细=notes,新件=added)


def _newdoc_rows(m):
    return [d['条目']['版本'] for d in m.get('新件',[])]


def _newdoc_precheck(m,info,install=False):
    root,_=_collab_home(readonly=True)
    name='precheck-'+_fp([m['归属'],m['原清单号'],info['采集号']])+'.json'
    if install:_solo_file(root,name,info)
    point=_guard_path(root/name)
    _board_check(point.exists() and read(point)==info,'NEW_LOOKUP 缺少本票相同主件的下载前核对')


def _newdoc_fetchmark(m,ticket):
    root,_=_collab_home(readonly=True)
    return _guard_path(root/('fetchmark-'+_fp([m['归属'],m['原清单号'],ticket])+'.json'))


def _newdoc_check(folder,job,m,attempt,packet,vid):
    check=_board_check
    check(all(urlsplit(packet[k]).hostname in m['来源主机'] for k in ('详情链接','原文链接')),
          'NEW_HOST 来源不在负责人核定范围')
    issued=packet['详情链接']==packet['原文链接']
    row=_discovery_check(folder,job,attempt,packet,vid,issued=issued)
    identity={k:packet[k] for k in ('标题','本件文号','制发机关','发文地区','原文链接','详情链接')}
    candidate=_filing_recheck(folder,m,attempt,packet) if issued else dict(identity,采集号=attempt['采集号'])
    _newdoc_precheck(m,candidate)
    evidence=folder/'evidence'/('fetch-'+attempt['采集号'])
    stamp=_newdoc_fetchmark(m,attempt['采集号'])
    if stamp.exists() or stamp.with_suffix('.ok.json').exists() or evidence.exists():
        request=read(_evidencecare_path(evidence/'请求.json'))
        proof=read(_evidencecare_path(evidence/'结果.json'))
        receipt=read(_evidencecare_path(stamp.with_suffix('.ok.json')))
        check(read(_evidencecare_path(stamp))==request and receipt==dict(凭据摘要=_fp([request,proof]))
              and request['身份摘要']==_fp(candidate) and request['详情摘要']==packet['详情摘要']
              and proof['已取得原件'] and proof['下载核对']['HTTP']==200 and
              packet['原件路径']==proof['原件路径']==(evidence/'main.pdf').relative_to(folder).as_posix()
              and packet['摘要值']==proof['下载核对']['摘要']==proof['摘要值']==
              file_facts(folder,(evidence/'response.bin').relative_to(folder).as_posix())['摘要值'],
              'NEW_FETCH 请求、响应或核验材料不一致')
    _city_recheck(folder,m,attempt,packet)
    plan=read(_guard_path(folder/'plan.json'))
    check(plan['开始']<=row['公布']<=plan['基准日'] and
          (row['状态'] not in ('现行有效','有效','部分修改') or
           (row['施行']<=plan['基准日'] and (not row.get('届满') or plan['基准日']<=row['届满']))),
          'NEW_DATE 公开日期或效力与本批时间窗不符')
    check(re.search('低空|无人机|无人驾驶航空器|通用航空|政务航空|eVTOL',row['标题']+''.join(packet['逐页文本']),re.I),
          'NEW_TOPIC 缺少低空政策依据')
    return row


def _newdoc_scan(folder,job,gaps,m,*,only=None):
    """Re-check the sealed page, the PDF, the review and shared permission conflicts before every write."""
    rows=_selection_scan(folder,job,gaps,only=only,extra=_newdoc_rows(m))
    checks={d['条目']['版本']['版本号']:d for d in m.get('新件',[])}
    for item in rows:
        vid=item['版本号']
        if vid not in checks or item['状态']!='合格':continue
        case=checks[vid]
        doc,attempt=case['条目'],case['尝试']
        try:
            packet=_newdoc_packet(folder,doc['核验路径'])
            ok=(_fp(packet)==doc['核验摘要'] and
                not any(g['编号']==attempt['编号'] for g in gaps) and
                _newdoc_check(folder,job,m,attempt,packet,vid)==doc['版本'] and
                _intake_pin(item)==doc['锁定'])
        except (OSError,KeyError,TypeError,ValueError,AttributeError,IndexError,RuntimeError):
            ok=False
        if not ok:item.update(状态='隔离',代码='PDF_PIN_CHANGED',原因='新件核验材料变化，保留原始凭据')
    return rows


def _newdoc_packet(folder,rel):
    _board_check(isinstance(rel,str) and rel.startswith('logs/') and rel.endswith('.json') and
                 file_facts(folder,rel)['大小']<=8*1024*1024,'NEW_PACKET 核验材料位置或大小不符')
    return read(_evidencecare_path(folder/rel))


def _newdoc_decide(folder,binding,job,order,m,attempt,rel,remote,history):
    data=read(_guard_path(folder/'results.json'))
    before=data['文件版本']+_newdoc_rows(m)
    taken={r.get('版本号') for r in before}
    taken.update('V'+str(r.get('文件号'))[1:] for r in before)
    taken.update(t.get('新件版本') for visits in history.values() for t in visits)
    last=max((int(v[1:]) for v in taken if isinstance(v,str) and re.fullmatch('V[0-9]{3}',v)),default=0)
    vid='V%03d'%(last+1) if last<999 else ''
    if not vid:return dict(状态='隔离',代码='NEW_ID')
    if len(m['新件'])>=m['新件上限']:return dict(状态='待另批',代码='NEW_LIMIT')
    try:
        packet=_newdoc_packet(folder,rel)
        row=_newdoc_check(folder,job,m,attempt,packet,vid)
        pk=policy_key(row)
        sha=row['摘要值']
        proof={packet[k].replace(chr(92),'/').casefold() for k in ('原件路径','详情路径')}
        for v in before:
            try:other=policy_key(v)
            except (ValueError,TypeError,KeyError):other=None
            if other==pk and v.get('摘要值')==sha and v.get('公开归档') is True:
                if all(v.get(k)==row[k] for k in ('标题','制发机关','发文地区','本件文号','原文链接')):
                    continue
            if (other==pk or v.get('摘要值')==sha or v.get('原文链接')==row['原文链接']
                or (v.get('标题')==row['标题'] and v.get('制发机关')==row['制发机关'])):
                return dict(状态='隔离',代码='NEW_CONFLICT')
        gaps=_solo_attempts(folder)
        scan=_selection_scan(folder,job,gaps,extra=_newdoc_rows(m)+[row],only=[vid])
        if len(scan)!=1 or scan[0]['状态']!='合格':
            return dict(状态='隔离',代码=scan[0]['代码'] if scan else 'NEW_ID')
        summaries,ready=_intake_screen(folder,binding,scan,remote)
        if summaries[0]['状态']=='复用':return dict(状态='复用',代码='PDF_INDEXED')
        if not ready:return dict(状态='隔离',代码=summaries[0]['代码'])
        if any(v.get('摘要值')==sha for v in before):return dict(状态='已有本地件',代码='NEW_LOCAL')
        old_paths={str(t.get('证据','')).replace(chr(92),'/').casefold() for vv in history.values() for t in vv}
        if old_paths & proof or any(t.get('摘要值')==sha for vv in history.values() for t in vv):
            return dict(状态='隔离',代码='NEW_HISTORY')
        if any(v.get('摘要值')==sha or str(v.get('路径','')).replace(chr(92),'/').casefold() in proof
               for v in data['附件']):return dict(状态='隔离',代码='NEW_ATTACHMENT')
        return dict(状态='已核待归档',代码='NEW_READY',次序=len(m['新件'])+1,版本=row,锁定=ready[0],
                    核验路径=rel,核验摘要=_fp(packet))
    except (ValueError,OSError,AttributeError,KeyError,TypeError,IndexError,RuntimeError) as exc:
        match=re.match(r'NEW_[A-Z_]{1,30}\b',str(exc))
        return dict(状态='隔离',代码=match.group() if match else 'NEW_REVIEW')


def _newdoc_prepare(folder,root,binding,job,order,a,slot,feed,facts,history,rows,state):
    """Write no mutable approval list. A torn write before next_batch leaves an inert private file."""
    m=_intake_list(folder,binding,job,order)
    _board_check(m['格式']=='cycle-2' and slot['编号'] in m['起始次数']
                 and slot['指令号']==order['记录号'] and slot['本机轮']==a.run,'本指令未批准新件归档')
    remote=_intake_remote(folder,a,binding,state,job,rows)
    _board_check(not remote['未登记'] and not remote['未决'],'先核清未决上传')
    obj=read(folder/feed)
    entry=obj['记录'][0]
    attempt=dict(entry,摘要值=facts['摘要值'])
    decision=_newdoc_decide(folder,binding,job,order,m,attempt,a.discovery,remote,history)
    try:
        review=_newdoc_packet(folder,a.discovery)
        signature=_fp({k:v for k,v in review.items() if k not in ('详情路径','原件路径')})
    except (ValueError,OSError,AttributeError,KeyError,TypeError,RuntimeError):
        signature=_fp(a.discovery)
    doc=dict(decision,对照=signature,范围号=m['范围号'],批准=m['原清单号'],归属=m['归属'],指令=order['记录号'],
             采集号=slot['采集号'],观察=_newdoc_event(attempt))
    seal=_fp(doc)
    _solo_file(root,'newdoc-'+seal+'.json',doc)
    entry.update(新件凭据=seal,新件指令=order['记录号'],新件版本=doc.get('版本',{}).get('版本号',''))
    return _solo_file(folder,'logs/cycle-entry-'+_fp(obj)+'.json',obj),dict(
        新件状态=decision['状态'],新件代码=decision['代码'],新件版本=entry['新件版本'],允许上传=False)


def _newdoc_export(folder,binding,job,order,m,state,remote,scan,rows,a):
    """Export only independently closed records alongside the unchanged original results."""
    check=_board_check
    out=a.out
    check(not out.resolve().is_relative_to(folder) and out.suffix=='.json' and not out.exists(),
          '请使用原批次外全新私有 JSON 文件')
    check(not remote['未登记'] and not remote['未决'],'存在未决实物，先对账')
    data=read(_guard_path(folder/'results.json'))
    history=[(order,m,scan)]
    if a.history:
        history=[]
        gaps=_solo_attempts(folder)
        for cmd in rows:
            if (cmd['类型']!='指令' or cmd['结果']!='连续采集' or
                any(cmd[k]!=job[k] for k in ('任务号','轮次','执行端')) or
                not json.loads(cmd['数据'])['对象'].startswith(('C2-','C3-'))):continue
            sealed=_intake_list(folder,binding,job,cmd)
            history.append((cmd,sealed,_newdoc_scan(folder,job,gaps,sealed)))
    added=[]
    used={r['版本号'] for r in data['文件版本']}
    for cmd,sealed,screen in history:
        by_id={r['版本号']:r for r in screen}
        for case in sealed.get('新件',[]):
            doc=case['条目']
            pin=doc['锁定']
            row=_intake_record(pin,state)
            if not row or not _intake_marker(folder,cmd,pin,row):continue
            check(pin['版本号'] not in used and _intake_match(pin,by_id.get(pin['版本号'])),
                  '已登记新件发生变化或版本号有重复，暂停导出')
            used.add(pin['版本号'])
            data['文件版本'].append(doc['版本'])
            added.append(dict(版本号=pin['版本号'],尝试记录号=case['尝试']['记录号'],
                              索引记录号=row['记录号'],指令号=cmd['记录号']))
    data['本指令新件' if not a.history else '本轮历次新件']=added
    write(out,data)
    return dict(状态='已生成私有合并副本',已导出新件=len(added),原批次已更改=False,新件关联=added)


def _newdoc_selftest():
    check=_board_check
    hosts=['example.gov.cn']
    check(_newdoc_policy(1,hosts)['来源主机']==hosts,'新件范围失配')
    for n,names in [(0,hosts),(1,[]),(21,hosts),(1,['*.gov.cn']),(1,['example.gov.cn.invalid'])]:
        try:_newdoc_policy(n,names)
        except ValueError:continue
        raise ValueError('新件授权未拦截无效主机或额度')
    return dict(状态='离线通过',离线通过=True,虚构演练=True,允许上传=False,总表已更改=False)


def _newdoc_lookup(folder,binding,job,m,slot,rel,remote):
    """Consult both inventories before fetching a primary PDF. This grants no upload or indexing right."""
    check=_board_check
    check(m['格式']=='cycle-2' and slot['编号'] in m['起始次数'] and
          not remote['未决'] and not remote['未登记'],'未批准新件或存在未决文件')
    check(rel.startswith('logs/') and rel.endswith('.json') and file_facts(folder,rel)['大小']<=16384,
          '请使用本批 logs 下的单件公开身份文件')
    info=read(_evidencecare_path(folder/rel))
    keys=('标题','本件文号','制发机关','发文地区','原文链接','详情链接','采集号')
    check(isinstance(info,dict) and set(info)==set(keys) and all(present(info[k]) for k in keys)
          and info['采集号']==slot['采集号'] and info['发文地区']==job['地区'] and
          _policy_number(info['本件文号']),'新件预查须为本票、本地区的明确文号主件')
    for value in info.values():_board_text(value)
    check(all(_policy_url(info[k])==info[k] and info[k].startswith('https://') and
              urlsplit(info[k]).hostname in m['来源主机'] for k in ('详情链接','原文链接'))
          and info['详情链接']!=info['原文链接'],'核准域名或链接不符')
    pk=policy_key(info)
    status='未见同件'
    data=read(_guard_path(folder/'results.json'))
    for row in data['文件版本']+_newdoc_rows(m)+list(remote['索引'].values()):
        if row.get('附件标识'):continue
        try:same=policy_key(row)==pk
        except (ValueError,TypeError,KeyError):same=False
        if same or row.get('原文链接')==info['原文链接'] or (row.get('标题'),row.get('制发机关'))==(info['标题'],info['制发机关']):
            if not all(info[k]==row.get(k) for k in keys[:5]) or row.get('公开归档') is False:
                status='同件身份、许可或来源变化，转复核'
                break
            status='在册，先核对复用' if pk in remote['索引'] else '已有本地件，先核对复用'
    if status=='未见同件' and len(m['新件'])>=m['新件上限']:status='新件额度已满'
    root,_=_collab_home(readonly=True)
    if _guard_path(root/('pending-'+_fp([binding['空间标识'],binding['根目录标识']])+'-'+pk+'.json')).exists():
        status='本机已有待归档件，先对账'
    if status=='未见同件':_newdoc_precheck(m,info,install=True)
    return dict(状态=status,政策键=pk,可核对主件=status=='未见同件',允许上传=False,已取得原件=False)
