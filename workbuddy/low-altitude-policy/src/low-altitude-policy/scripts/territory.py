# Offline national queue. Shares the bundled catalog, keyword dictionary and plan writer.
# A code and its official path are both part of the identity. Priority and roster are not.
def _territory_id(code,area,start,end,groups):
    return 'T'+digest([code,area,start,end,sorted(set(groups))])


def _territory_text(code,area,start,end,groups):
    return (f'低空政策本级检索 {code} {area} {start} 至 {end}。组别 '+','.join(sorted(set(groups)))+
            '。先核团队索引和停用入口，复用原件，只补缺失及变化。留存分页、附件、效力与异常证据。')


def _territory_opts(start,end,codes,focus,exact,annual,groups,limit,preview):
    check=_board_check
    first,last=iso(start),iso(end)
    check(first and last and first<=last and first.year>=2023,'请给出 2023 年起的有效闭区间')
    check(last.year<=2026 or last.year==2027 and preview is True,
          '2026 之后仅允许 --preview-2027 临时预览 2027 年，待底册更新前暂缓')
    check(all(type(b) is bool for b in (exact,annual,preview)),'拆分选项有误')
    check(all(type(v) is list and all(isinstance(x,str) for x in v) for v in (codes,focus,groups)),
          '地区、优先区域和检索组应为列表')
    check(codes and all(re.fullmatch('[0-9]{6}',x) and x not in _CAT_OUT for x in codes+focus),
          '请指定六位内地代码或内部根 000000，港澳台仅单列不排程')
    check(groups and '通用' not in groups and set(groups)<=_guide_terms().keys(),'请选择正式检索组')
    groups=sorted(set(groups)|{'X1','X2'})
    check(type(limit) is int and len(groups)<=limit<=10000,'分片组合上限须容纳单地区全部组且不超过 10000')
    return dict(开始=start,基准日=end,区域=sorted(set(codes)),重点=sorted(set(focus)),只取本级=exact,
                逐年=annual,检索组=groups,每片上限=limit,暂借底册=preview and last.year==2027)


def _territory_windows(opts):
    """Use both sides of a change year. A year-end observation cannot date the transition."""
    left,right=iso(opts['开始']),iso(opts['基准日'])
    roots,focus=set(opts['区域']),set(opts['重点'])
    selected,matched=set(),set()
    windows={}
    yearly=Counter()
    sources={}
    for year in range(left.year,right.year+1):
        y=min(year,2026)
        data,paths=_catalog(y)
        prior,old=_catalog(y-1) if 2024<=year<=2026 else (data,paths)
        snap=_catalog_summary(y)
        sources[str(year)]=dict(底册=snap['区划版本'],指纹=snap['版本指纹'],暂借=year!=y)
        lo=max(left,date(year,1,1)).isoformat()
        hi=min(right,date(year,12,31)).isoformat()
        for code in sorted((paths.keys()|old.keys())-_CAT_OUT):
            changed=paths.get(code)!=old.get(code)
            variants=((data,paths,'新增或变更后'),(prior,old,'退出或变更前')) if changed else ((data,paths,''),)
            for table,names,reason in variants:
                if code not in names:continue
                area=names[code]
                ancestors={code}
                c=code
                while c!=_CAT_ROOT:
                    c=table[c][1]
                    ancestors.add(c)
                match=roots & ({code} if opts['只取本级'] else ancestors)
                if not match:continue
                selected.update(match)
                matched.update(focus & ancestors)
                depth=table[code][2] if code!=_CAT_ROOT else 0
                held=changed or year!=y
                if changed:reason=f'{year} 年{reason}，核生效日与历史归属'
                if year!=y:reason='暂借 2026 区划，待 2027 底册复核'
                key=(code,area,depth,reason,bool(focus & ancestors))
                # Explicit annual mode and changes never cross a year boundary.
                spans=windows.setdefault(key,[])
                if not spans or opts['逐年'] or held or iso(spans[-1][1]).year!=year-1:
                    spans.append([lo,hi])
                else:spans[-1][1]=hi
                yearly[year,code[:2]+'0000',held]+=1
    _board_check(selected==roots,'所选年度内无此区域代码，请核对历史版本')
    _board_check(matched==focus,'重点代码未命中当前范围，请使用范围内地区或其上级')
    return windows,yearly,sources


def _territory_build(opts):
    groups=opts['检索组']
    windows,yearly,sources=_territory_windows(opts)
    queue=[]
    seen=set()
    for (code,area,depth,note,focus),spans in windows.items():
        priority=('P0' if depth<=1 or focus else 'P1' if depth==2 else 'P2')
        why='重点区域' if focus else ('国家统一依据','省级统筹','地级承接','县级落地')[depth]
        for start,end in spans:
            task=_territory_id(code,area,start,end,groups)
            _board_check(task not in seen,'任务号冲突，请复核范围')
            seen.add(task)
            queue.append(dict(任务号=task,代码=code,地区=area,层级=_CAT_LVL[depth],
                              归档相对目录='国家/'+area if depth else '国家',
                              开始=start,基准日=end,检索组=groups,优先级=priority,优先依据=why,
                              任务要求=_territory_text(code,area,start,end,groups),
                              需核区划=bool(note),区划提示=note))
    # Interleave provinces within the same priority rather than exhausting a single province first.
    counts=Counter()
    def rank(t):
        key=(t['需核区划'],t['优先级'])
        bucket=key+(t['代码'][:2],)
        counts[bucket]+=1
        return key+(counts[bucket],t['代码'],t['开始'])
    queue.sort(key=lambda t:(t['代码'],t['开始'],t['地区']))
    queue.sort(key=rank)
    capacity=opts['每片上限']//len(groups)
    for n,t in enumerate(queue):t['分片']='B'+str(n//capacity+1).zfill(5)
    # Reconcile the projected work to the annual area universe, including unresolved boundary years.
    actual=Counter()
    for t in queue:
        for y in range(iso(t['开始']).year,iso(t['基准日']).year+1):
            actual[y,t['代码'][:2]+'0000',t['需核区划']]+=1
    _board_check(actual==yearly,'年度口径与拆分结果不符')
    totals=dict(地区路径数=len({(t['代码'],t['地区']) for t in queue}),任务包数=len(queue),
                每包组数=len(groups),计划组合=len(queue)*len(groups),分片数=(len(queue)+capacity-1)//capacity,
                需核区划数=sum(t['需核区划'] for t in queue),优先级=dict(Counter(t['优先级'] for t in queue)),
                已发布=0,允许自动开工=False)
    annual=[dict(年度=y,省级代码=p,需核区划=h,路径数=n,年度组合=n*len(groups))
            for (y,p,h),n in sorted(yearly.items())]
    payload=dict(格式='territory-1',参数=opts,底册=sources,检索词指纹=_fp(_guide_terms()),
                 摘要=totals,年度核对=annual,任务包=queue)
    return dict(清单号=_fp(payload),**payload)


def _territory_read(path):
    path=Path(path)
    if path.is_dir():path=path/'任务包.json'
    _board_check(_guard_path(path).stat().st_size<=32*1024*1024,'拆分文件过大，须按有效清单核对')
    raw=read(path)
    _board_check(isinstance(raw,dict) and isinstance(raw.get('参数'),dict),'缺少标准拆分参数')
    p=raw['参数']
    try:
        opts=_territory_opts(p['开始'],p['基准日'],p['区域'],p['重点'],p['只取本级'],p['逐年'],
                             p['检索组'],p['每片上限'],p['暂借底册'])
    except KeyError:raise ValueError('拆分参数缺失') from None
    expected=_territory_build(opts)
    _board_check(_fp(raw)==_fp(expected),'清单与当前底册、检索组或重算任务不一致，请核对原批次及变更，不覆盖原件')
    return expected


def _territory_load(path):
    return _territory_read(path)['任务包']


def _territory_export(out,doc):
    rows=doc['任务包']
    out.mkdir(parents=True,exist_ok=False)
    keys='任务号 代码 地区 层级 归档相对目录 开始 基准日 检索组 优先级 优先依据 需核区划 区划提示 分片 任务要求'.split()
    _catalog_csv(out/'任务包.csv',keys,([(' '.join(t[k]) if k=='检索组' else t[k]) for k in keys] for t in rows))
    keys='任务号 代码 地区 开始 基准日 区划提示'.split()
    _catalog_csv(out/'区划待核.csv',keys,([t[k] for k in keys] for t in rows if t['需核区划']))
    keys='年度 省级代码 需核区划 路径数 年度组合'.split()
    _catalog_csv(out/'分年核对.csv',keys,([r[k] for k in keys] for r in doc['年度核对']))
    def shards():
        first=1
        for tag,items in itertools.groupby(rows,key=lambda t:t['分片']):
            part=list(items)
            yield [tag,first,first+len(part)-1,len(part),sum(len(t['检索组']) for t in part),
                   sum(t['需核区划'] for t in part)]
            first+=len(part)
    _catalog_csv(out/'分片索引.csv','分片 首包序号 末包序号 任务包数 计划组合 需核区划数'.split(),shards())
    # The machine-readable manifest is the final output; auxiliary sheets cannot authorize a write.
    write(out/'任务包.json',doc)


def _territory_parser(sub):
    p=sub.add_parser('territory').add_subparsers(dest='action',required=True)
    for action in ('split','extend','verify','open','compare'):
        g=p.add_parser(action)
        if action!='verify':g.add_argument('--out',type=Path,required=True)
        if action!='split':g.add_argument('--manifest',type=Path,required=True)
        if action in ('split','extend'):
            g.add_argument('--as-of',required=True)
            g.add_argument('--preview-2027',dest='preview',action='store_true')
        if action=='split':
            g.add_argument('--start',required=True)
            g.add_argument('--code',action='append')
            g.add_argument('--focus',action='append')
            g.add_argument('--exact',action='store_true')
            g.add_argument('--annual',action='store_true')
            g.add_argument('--max-cells',type=int,default=10000)
            choice=g.add_mutually_exclusive_group()
            choice.add_argument('--group',action='append')
            choice.add_argument('--preset',choices=('base','core','sales','full'))
        if action=='compare':g.add_argument('--other',type=Path,required=True)
        if action=='open':g.add_argument('--task',required=True)


def _territory_run(a):
    if a.action=='split':
        groups=a.group or {'core':_CAT_BASE,'base':_CAT_BASE,'sales':_CAT_SALES,
                           'full':[k for k in _guide_terms() if k!='通用']}[a.preset or 'core']
        opts=_territory_opts(a.start,a.as_of,a.code or [_CAT_ROOT],a.focus or [],a.exact,a.annual,
                             groups,a.max_cells,a.preview)
    else:
        previous=_territory_read(a.manifest)
        if a.action=='compare':return _territory_compare(previous,_territory_read(a.other),a.out)
        if a.action=='verify':
            return dict(清单号=previous['清单号'],**previous['摘要'],核对='按原范围重算一致，未核实采集进度')
        if a.action=='open':
            item=next((t for t in previous['任务包'] if t['任务号']==a.task),None)
            _board_check(item is not None and not item['需核区划'],'当前清单无此任务或区划生效边界未核')
            r=plan(argparse.Namespace(region=[item['地区']],group=item['检索组'],mode='topic',
                                      topic='低空经济政策与项目跟踪',start=item['开始'],as_of=item['基准日'],
                                      out=a.out,exact_region=True))
            return dict(任务号=item['任务号'],清单号=previous['清单号'],允许自动开工=False,**r)
        p=previous['参数']
        start=date.fromordinal(iso(p['基准日']).toordinal()+1).isoformat()
        opts=_territory_opts(start,a.as_of,p['区域'],p['重点'],p['只取本级'],p['逐年'],
                             p['检索组'],p['每片上限'],a.preview)
    doc=_territory_build(opts)
    _territory_export(a.out,doc)
    report=dict(清单号=doc['清单号'],**doc['摘要'],开始=opts['开始'],基准日=opts['基准日'],
                说明='仅离线任务清单。国家含内部根，港澳台单列。区划变动年度留候选，2026 底册仅含已知增量。')
    if a.action=='extend':report.update(前次清单号=previous['清单号'],前次进度='未核，原有未完任务保留')
    return report


def _territory_parts(primary,other):
    """Partition each package into group-time rectangles, preserving both task identifiers."""
    index={}
    for item in other:
        index.setdefault((item['代码'],item['地区']),[]).append(item)
    for v in index.values():v.sort(key=lambda x:x['开始'])
    for task in primary:
        cursor=iso(task['开始']).toordinal()
        end=iso(task['基准日']).toordinal()
        groups=set(task['检索组'])
        for item in index.get((task['代码'],task['地区']),[]):
            lo=max(cursor,iso(item['开始']).toordinal())
            hi=min(end,iso(item['基准日']).toordinal())
            if hi<lo:continue
            if lo>cursor:yield task,None,cursor,lo-1,groups
            common=groups.intersection(item['检索组'])
            if common:yield task,item,lo,hi,common
            if common!=groups:yield task,None,lo,hi,groups-common
            cursor=hi+1
        if cursor<=end:yield task,None,cursor,end,groups


def _territory_compare(before,after,out):
    old,new=before['任务包'],after['任务包']
    labels=('重叠待核','本次新增','前次独有')
    tables={key:[] for key in labels}
    volume=Counter()
    for primary,other,label in [(new,old,labels[1]),(old,new,labels[2])]:
        for task,pair,lo,hi,groups in _territory_parts(primary,other):
            if label==labels[2] and pair:continue
            kind=labels[0] if pair else label
            a,b=(task,None) if label==labels[2] else (pair,task)
            held=task['需核区划'] or bool(pair and pair['需核区划'])
            size=(hi-lo+1)*len(groups)
            volume[kind]+=size
            tables[kind].append([task['代码'],task['地区'],date.fromordinal(lo).isoformat(),
                                  date.fromordinal(hi).isoformat(),' '.join(sorted(groups)),size,
                                  a['任务号'] if a else '',b['任务号'] if b else '',held])
    def measure(q):
        return sum(((iso(t['基准日'])-iso(t['开始'])).days+1)*len(t['检索组']) for t in q)
    common=volume[labels[0]]
    _board_check(measure(old)==common+volume[labels[2]] and measure(new)==common+volume[labels[1]],
                 '重叠、前次独有和新增范围未能对齐')
    out.mkdir(exist_ok=False,parents=True)
    for key,rows in tables.items():
        _catalog_csv(out/(key+'.csv'),'代码 地区 开始 基准日 检索组 组合日 前次任务号 本次任务号 需核区划'.split(),rows)
    result=dict(前次清单号=before['清单号'],本次清单号=after['清单号'],组合日={k:volume[k] for k in labels},
                分段数={k:len(tables[k]) for k in labels},已发布=0,允许自动开工=False,
                说明='按代码、地区、检索组与自然日求交。重叠仅指计划范围，另核总表、缺口和原件。前次独有不得删除。')
    write(out/'清单比对.json',result)
    return result
