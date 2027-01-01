# Compare verified public procurement snapshots. No fetching, board writes or approvals here.
_tracking_schema='procurement-tracking-1'


def _tracking_record(row):
    fields='id title date buyer name stage number method budget amount rate supplier supplier_role related sha256 url'
    _board_check(isinstance(row,dict) and set(row)==set(fields.split()),'采购快照缺少公告字段或含多余信息')
    _notice_check(row)
    url=row['url']
    _board_check(validurl(url) and len(url)<=2048 and
                 re.fullmatch(r'https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}/[\w./-]+(?:\?id=[0-9]{1,32})?',url),
                 '需要公开公告原址，不得含登录信息或私有参数')
    _pulse_private(row)
    return dict(row)


def _tracking_prior(old):
    if old is None:
        return {},{},{},set(),set(),set()
    _board_check(isinstance(old,dict) and old.get('schema')==_tracking_schema and
                 old.get('状态摘要')==_fp({k:v for k,v in old.items() if k!='状态摘要'}) and
                 old.get('允许自动派单') is False and old.get('允许自动归档') is False,
                 '上期采购快照格式或摘要不符，请在原目录核对')
    def table(field):
        data=old.get(field)
        _board_check(isinstance(data,dict) and all(isinstance(v,dict) and k==v.get('id')
                                                   for k,v in data.items()),'历史公告标识不符')
        return {k:_tracking_record(row) for k,row in data.items()}
    base,aliases,pending=(table(k) for k in ('records','别名','待核版本'))
    all_rows={**base,**aliases}
    owners={v['sha256'] for v in base.values()}
    _board_check(not base.keys() & aliases.keys() and len(owners)==len(base) and
                 all(v['sha256'] in owners for v in aliases.values()) and
                 all(k in all_rows and v['url']==all_rows[k]['url'] and
                     v['sha256']!=all_rows[k]['sha256'] for k,v in pending.items()),'上期采购版本指向异常')
    missing=set(old['差异']['本轮未见'])
    active={v['任务键'] for v in old['复核建议']}
    history=set(old['累计建议键'])
    _board_check(missing<=all_rows.keys() and active<=history,'上期采购复核记录不一致')
    return base,aliases,pending,missing,active,history


def _tracking_plan(rows,prior=None):
    """Compare only the notices actually read this round, never an inferred listing."""
    base,aliases,pending,missing,active,history=_tracking_prior(prior)
    _board_check(isinstance(rows,list),'请提供本轮实取的公告列表')
    actual={}
    for row in rows:
        item=_tracking_record(row)
        key=item['id']
        _board_check(key not in actual,'本轮存在重复公告标识')
        actual[key]=item
    anchors={**base,**aliases}
    sources={v['url']:k for k,v in anchors.items()}
    _board_check(len(sources)==len(anchors),'历史公告地址重复')
    by_digest={v['sha256']:k for k,v in base.items()}
    diff={k:[] for k in ('新增','内容未变','重新见到','恢复原摘要','变更待核','同内容多地址待核','本轮未见')}
    for key,row in sorted(actual.items()):
        url,sha=row['url'],row['sha256']
        _board_check(sources.setdefault(url,key)==key and
                     (key not in anchors or url==anchors[key]['url']),'地址与公告标识不一致')
        if key not in anchors:
            anchors[key]=row
            if sha in by_digest:
                aliases[key]=row
            else:
                by_digest[sha]=key
                base[key]=row
                diff['新增'].append(key)
            continue
        if key in missing:
            diff['重新见到'].append(key)
        known=anchors[key]
        last=pending.get(key,known)
        if last['sha256']==sha:
            _board_check(row==last,'同一原件的提取字段发生变化，请复核解析规则')
            diff['内容未变'].append(key)
        elif sha==known['sha256']:
            _board_check(row==known,'原摘要对应字段不一致，请复核解析规则')
            diff['恢复原摘要'].append(key)
            del pending[key]
        else:
            # Retain the original and the latest differing copy. Never accept a revision implicitly.
            pending[key]=row

    # Detect collisions even if a changed version now matches a different source.
    duplicates={}
    for row in itertools.chain(anchors.values(),pending.values()):
        group=duplicates.setdefault(row['sha256'],{})
        if group:
            other=next(iter(group.values()))
            _board_check(all(other[k]==row[k] for k in row if k not in ('id','url')),
                         '同一摘要的公告字段不一致')
        group[row['id']]=row
    for sha,group in sorted(duplicates.items()):
        if len(group)<2:continue
        owner=by_digest.get(sha,min(group))
        diff['同内容多地址待核'].extend([[k,owner] for k in sorted(group.keys()-{owner})])
    diff['同内容多地址待核']=sorted([list(t) for t in {tuple(p) for p in diff['同内容多地址待核']}])
    diff['变更待核']=[dict(id=k,old=anchors[k]['sha256'],new=v['sha256']) for k,v in sorted(pending.items())]
    diff['本轮未见']=sorted(anchors.keys()-actual.keys())
    stale=set(diff['本轮未见']) | set(pending) | {k for p in diff['同内容多地址待核'] for k in p}
    # A revised announcement may reference another project. Do not certify that project from
    # the former pairing while a potentially conflicting version is unreviewed.
    affected={(v['buyer'],v['name'],v['method']) for v in pending.values() if v['related']}
    result=_notice_pair([base[k] for k in sorted(base)])
    tasks={}
    def suggest(kind,keys,query,rank=1,version=None):
        key=_fp([kind,keys,version])[:24]
        tasks[key]=dict(任务键=key,优先级='P'+str(rank),动作=kind,关联=keys,检索提示=query)

    for k,v in pending.items():
        suggest('原文变更，核对两版',[k],v['name'],0,v['sha256'])
    for k,owner in diff['同内容多地址待核']:
        suggest('同内容多地址，核对来源',[k,owner],anchors[owner]['name'],0)
    for k in diff['本轮未见']:
        suggest('本轮未见，复查原址与栏目',[k],anchors[k]['name'])
    paired=[]
    referenced=set()
    for p in result['projects']:
        keys=[p['notice'],*sorted(p['candidates'])]
        referenced.update(p['candidates'])
        p['本轮已配对']=False
        if stale.intersection(keys) or (p['buyer'],p['name'],base[p['notice']]['method']) in affected:
            p['status']='原证据需复核，历史链仅供对照'
            continue
        if not p['result']:
            action='人工核对歧义' if p['candidates'] else '补查结果'
            suggest(action,keys,p['buyer']+' “'+p['name']+'” 成交 结果 合同 验收',0 if p['candidates'] else 1)
        else:
            p['本轮已配对']=True
            paired.append(p['notice'])
            suggest('后续跟踪，不计在投',keys,p['name']+' '+(p['number'] or '')+' 验收 合同期限 运维 续采',2)
    for k in result['unmatched_results']:
        if k not in stale and k not in referenced:
            suggest('查原公示',[k],base[k]['name']+' 单一来源采购公示')
    advice=sorted(tasks.values(),key=lambda v:(v['优先级'],v['任务键']))
    info=dict(schema=_tracking_schema,records=base,别名=aliases,待核版本=pending,
              差异=diff,历史关联=result['projects'],本轮配对=paired,复核建议=advice,
              新建议=[v['任务键'] for v in advice if v['任务键'] not in history],
              恢复建议=sorted((tasks.keys() & history)-active),累计建议键=sorted(history | tasks.keys()),
              允许自动派单=False,允许自动归档=False)
    info['状态摘要']=_fp(info)
    return info


def _tracking_selftest():
    rows=[dict(_notice_parse(k,v),url='https://example.org/notice/detail.html?id='+k[1:])
          for k,v in _notice_samples().items()]
    first=_tracking_plan(rows)
    again=_tracking_plan(rows[::-1],first)
    _board_check(len(first['本轮配对'])==2 and len(first['新建议'])==3 and
                 len(again['差异']['内容未变'])==len(rows) and not again['新建议'],'增量去重演练失败')
    loss=_tracking_plan([row for row in rows if row['id']!='Z2'],again)
    back=_tracking_plan(rows,loss)
    _board_check(len(loss['本轮配对'])==1 and len(back['本轮配对'])==2 and
                 back['差异']['重新见到']==['Z2'] and not back['新建议'],'未见恢复演练失败')
    return dict(状态='通过',演练=True,首次建议数=len(first['新建议']),重放新增数=len(again['新建议']),
                重新见到数=len(back['差异']['重新见到']))
