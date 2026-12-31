"""Read-only cross-batch policy, finance and procurement evidence trace."""
def _trace_parser(sub):
    p=sub.add_parser('trace',help='离线核对政策、预算和采购链')
    modes=p.add_subparsers(dest='trace_cmd',required=True)
    for verb in ('prepare','scan','demo','selftest'):
        q=modes.add_parser(verb)
        if verb in ('prepare','scan'):
            q.add_argument('batches',nargs='+',type=Path)
        if verb=='scan':
            q.add_argument('--index',type=Path)
        if verb in ('scan','demo'):
            q.add_argument('--as-of',required=verb=='scan',default='2030-05-01')
        if verb!='selftest':q.add_argument('--out',type=Path,required=True)


_trace_schema='policy-trace-1'
_trace_next={('政策','政策'):'政策依据',('政策','资金'):'资金下达',('政策','预算'):'预算安排',
             ('资金','预算'):'预算安排',('预算','意向'):'采购意向',('意向','招标'):'招标实施',
             ('招标','结果'):'确定结果',('结果','合同'):'签订合同'}
_trace_stage={
    '资金':'资金下达 专项资金下达 转移支付 下达 财政下达',
    '预算':'财政预算 预算安排 预算调整 调整后预算 部门预算 预算批复',
    '意向':'采购意向 意向公开 意向公告 采购意向公开',
    '招标':'招标公告 采购公告 公开招标 竞争性磋商 竞争性谈判 询价 磋商公告',
    '结果':'中标 成交 中标结果 成交结果 结果公告 中标公告 成交公告 中标（成交）结果公告',
    '合同':'采购合同 合同公告 合同签订 签约'}
_trace_dims='项目号 实施地区 采购人 年度'.split()
_trace_change={'更正','预算调整','终止','重招'}
_trace_edit='类型 动作 项目号 项目名称 采购人 实施地区 年度 标包 轮次 日期 业务编号 金额 单位 金额性质 币种 截止日 采购方式 供应商 复核人 核验日'.split()
_trace_flags='原文已核 主体已核 范围已核 条款仍适用 主体官网已核'.split()


def _trace_val(r,k):
    s=r.get(k)
    return str(s).strip() if type(s) in (int,str) else ''


def _trace_date(s):
    try:return iso(s)
    except ValueError:return None


def _trace_group(n):
    return tuple(n[k] for k in _trace_dims)


def _trace_kind(s):
    for typ,words in _trace_stage.items():
        if s in [typ,*words.split()]:return typ
    if any(t in s for t in ('废标','流标','撤销','终止','更正')):
        if '结果' in s or '中标' in s or '成交' in s:return '结果'
        if '招标' in s or '采购' in s or '流标' in s or '废标' in s:return '招标'
    return '待分类'


def _trace_rows(data,key,idkey):
    out={}
    rows=data.get(key,[])
    if type(rows)!=list:raise ValueError(key+'须为数组')
    for row in rows:
        if type(row)!=dict or not present(row.get(idkey)) or row[idkey].strip()!=row[idkey] or row[idkey] in out:
            raise ValueError(key+'缺少唯一'+idkey)
        out[row[idkey]]=row
    return out


def _trace_new_edge(a,b,rel,reason):
    return dict(关联号='L'+digest([a,b,rel]),上游=a,下游=b,关系=rel,提出依据=reason,
                原文短摘='',定位='',跨号依据='',复核人='',核验日='',关联已核=False)


def _trace_prepare(batches):
    """IDs are scoped to a batch, never to a bare V001, project title or company."""
    from collections import defaultdict
    sources={}; context={}; refs=[]; modes=set(); observed={}
    for path in batches:
        f=path/'results.json' if path.is_dir() else path
        if f.name!='results.json' or f.is_symlink() or not f.is_file():raise ValueError('请指定批次目录或 results.json')
        d=read(f)
        if not isinstance(d,dict) or not any(k in d for k in ('文件版本','项目事件','资金批次')):
            raise ValueError('批次须含文件版本、资金批次或项目事件表')
        scope=_trace_val(d,'范围号') or digest(d)
        batch='B'+digest(scope)
        if batch in sources:
            if observed[batch]!=f.resolve():raise ValueError('同范围存在两个批次副本，请明确选取一个快照')
            continue
        observed[batch]=f.resolve()
        sources[batch]=_fp(d)
        versions=_trace_rows(d,'文件版本','版本号')
        clauses=_trace_rows(d,'条款','条款号')
        attachments=_trace_rows(d,'附件','附件号')
        funding=_trace_rows(d,'资金批次','记录号')
        events=_trace_rows(d,'项目事件','事件号')
        fake=d.get('虚构示例') is True or any('虚构' in _trace_val(v,'标题') or
             '.invalid/' in _trace_val(v,'原文链接') for v in versions.values())
        modes.add(fake)
        byver=defaultdict(list)
        for att in attachments.values():byver[_trace_val(att,'版本号')].append(att)
        used={_trace_val(r,'条款号') for r in [*funding.values(),*events.values()]}
        policy=defaultdict(list); byid={}
        def add(table,k,r,c,v,typ):
            vid=_trace_val(v,'版本号')
            q='N'+digest([batch,table,k])
            if q in context:raise ValueError('节点号重复')
            row={field:_trace_val(r,field) for field in _trace_edit}
            row.update({field:r.get(field) is True for field in _trace_flags})
            stage=_trace_val(r,'阶段')
            if not row['动作']:
                row['动作']='调整' if stage in ('预算调整','调整后预算') else next(
                    (a for a in ('更正','终止','废标','流标','撤销') if a in stage),'原始')
            row.update(节点号=q,来源批次=batch,来源表=table,本地号=k,版本号=vid,条款号=_trace_val(c,'条款号'),
                       原项目号=_trace_val(r,'项目号'),原阶段=stage,类型=typ,标题=_trace_val(v,'标题'),
                       发文地区=_trace_val(v,'发文地区') or _trace_val(v,'地区'),发文层级=_trace_val(v,'发文层级'),
                       定位=_trace_val(c,'位置'),原文短摘=_trace_val(c,'原文短摘'),
                       主体官网已核=row['主体官网已核'] or v.get('主体官网已核') is True)
            if not row['实施地区']:row['实施地区']=_trace_val(r,'适用地区')
            if not row['业务编号']:row['业务编号']=_trace_val(r,'采购编号') or (_trace_val(v,'本件文号') if typ not in _tender_types else '')
            if not row['日期']:row['日期']=next((_trace_val(v,z) for z in ('公布','网页发布','印发','成文') if v.get(z)),'')
            if type(r.get('金额')) is float:row['金额']='待核浮点值 '+str(r['金额'])
            context[q]=(row,f.parent,v,c,byver[vid],r)
            byid[table,k]=q
            if typ=='政策':policy[vid].append(q)
        for table,records in [('资金批次',funding),('项目事件',events)]:
            for k,r in records.items():
                c=clauses.get(_trace_val(r,'条款号'),{})
                add(table,k,r,c,versions.get(_trace_val(c,'版本号'),{}),_trace_kind(_trace_val(r,'更正后阶段') or _trace_val(r,'阶段')))
        mentioned=set()
        for k,c in clauses.items():
            vid=_trace_val(c,'版本号');mentioned.add(vid)
            if k not in used:add('条款',k,c,c,versions.get(vid,{}),'政策')
        for vid,v in versions.items():
            if vid not in mentioned:add('文件版本',vid,{}, {},v,'政策')
        for r in _trace_rows(d,'引用关系','关系号').values():
            if r.get('关联类型') not in ('引用','落实','执行依据','实施依据','制定依据','申报依据','明示引用'):continue
            # Existing ledgers may reverse the direction. The citing clause must identify the downstream version.
            c=clauses.get(_trace_val(r,'依据条款'),{})
            x,y=(_trace_val(r,z) for z in ('起点版本','终点版本'))
            if x==y or c.get('版本号') not in (x,y):continue
            target=byid.get(('条款',c['条款号']))
            if target:
                other=y if c['版本号']==x else x
                for src in policy[other][:8]:refs.append((src,target,'政策依据','引用表 '+r['关系号']))
        for table,records in [('资金批次',funding),('项目事件',events)]:
            for k,r in records.items():
                q=byid[table,k]
                for tag,kind in [('上游事件号','项目事件'),('上游资金号','资金批次'),('上游条款号','条款')]:
                    old=byid.get((kind,_trace_val(r,tag)))
                    if old and old!=q:refs.append((old,q,'','批次已有指向'))
    if len(modes)!=1:raise ValueError('虚构演练与正式批次不得混用')
    ns={q:context[q][0] for q in sorted(context)}
    edges={}
    def suggest(a,b,rel,reason):
        left,right=ns[a],ns[b]
        rel=rel or _trace_next.get((left['类型'],right['类型']))
        if not rel:return
        edge=_trace_new_edge(a,b,rel,reason)
        edges.setdefault(edge['关联号'],edge)
    for ref in refs:suggest(*ref)
    # Index exact business references and exact project scopes. Candidate links have no financial effect.
    index=defaultdict(list); codes=defaultdict(list)
    for q,n in ns.items():
        if all(map(present,_trace_group(n))):index[_trace_group(n),n['类型']].append(q)
        if present(n['业务编号']):codes[n['业务编号']].append(q)
    for q,n in ns.items():
        keys=set(re.findall(r'[A-Za-z0-9][A-Za-z0-9_-]{3,79}',n['原文短摘']))
        keys.update(re.findall(r'[\u3400-\u9fff]{1,12}〔[0-9]{4}〕[0-9]+号',n['原文短摘']))
        for key in sorted(keys):
            for t in codes[key][:8]:
                if t!=q and ns[t]['类型']=='政策':suggest(t,q,'','原文出现相同编号')
        for (typ,dst),rel in _trace_next.items():
            if dst!=n['类型'] or typ=='政策':continue
            candidates=index[_trace_group(n),typ]
            if len(candidates)>64:continue
            for t in candidates:
                prev=ns[t]
                if (prev['标包'] not in ('项目整体',n['标包']) or prev['轮次'] and n['轮次'] and
                    prev['轮次']!=n['轮次'] or prev['日期']>n['日期']):continue
                if n['动作']!='原始' or prev['动作'] in _tender_stop:continue
                suggest(t,q,rel,'项目、采购人、地域、年度同组')
    return dict(格式=_trace_schema,虚构示例=modes.pop(),源快照=dict(sorted(sources.items())),
                节点=list(ns.values()),关联=[edges[k] for k in sorted(edges)]),context


def _trace_review(r,day,flag):
    reviewed=_trace_date(r.get('核验日'))
    if r.get(flag) is not True or not present(r.get('复核人')) or not reviewed or reviewed>day:
        return ['缺'+flag+'确认、复核人或有效核验日']
    if reviewed<(_trace_date(r.get('日期')) or date.min):return ['核验早于事实日期']
    return []


def _trace_node(item,ctx,day,cache):
    base,root,v,c,att,raw=ctx
    if (set(item)!=set(base) or any(item[k]!=base[k] for k in base if k not in _trace_edit+_trace_flags)
            or any(type(item[k])!=bool for k in _trace_flags)
            or any(type(item[k])!=str for k in _trace_edit)):
        raise ValueError('穿透索引基础字段或类型变动，请按源批次重新生成')
    n=dict(item)
    typ=n['类型']
    mistakes=_trace_review(n,day,'原文已核')
    if not n['范围已核'] or not n['主体已核']:mistakes.append('需核对主体和适用范围')
    if not all(present(n[k]) for k in ('标题','定位','原文短摘','业务编号','版本号','条款号')):
        mistakes.append('缺版本、条款、标题、业务编号、定位或原文短摘')
    if not _trace_date(n['日期']):mistakes.append('缺准确事实日期')
    if typ not in ('政策',*_trace_stage):mistakes.append('阶段不能直接归类，请核对原文')
    if base['类型']=='待分类' and typ=='政策':mistakes.append('资金或项目事件不得改填政策')
    if base['类型']!='待分类' and typ!=base['类型']:mistakes.append('类型与来源不符')
    for k in ('金额','单位','标包','轮次','采购人','年度','业务编号','实施地区'):
        if present(base[k]) and n[k]!=base[k]:mistakes.append(k+'与原始台账不符')
    if n['动作']!=base['动作'] and (base['动作']!='原始' or n['动作']=='原始'):mistakes.append('不得抹去既有变动')
    if any(present(_trace_val(raw,k)) and _trace_val(raw,k)!=n[k] for k in ('金额性质','币种','供应商','截止日','采购方式')):
        mistakes.append('原始金额口径、供应商、截止日或采购方式已改变')
    if not present(v.get('制发机关')) or not present(v.get('原件定位')) or v.get('正文')!='完整':
        mistakes.append('制发机关、原件定位或完整正文缺失')
    if re.search('草案|征求意见稿|拟废止',n['标题']+_trace_val(v,'文种')):mistakes.append('草案或拟议文件')
    if v.get('公布') and not _trace_date(v['公布']):mistakes.append('公布日期存疑')
    if (_trace_date(n['核验日']) or date.min)<(_trace_date(v.get('公布')) or date.min):mistakes.append('复核早于公开日期')
    try:
        _team_route(n)
    except ValueError:mistakes.append('核发文地区及层级')
    if typ=='政策':
        start,stop=(_trace_date(v.get(k)) for k in ('施行','届满'))
        if (v.get('状态') not in ('有效','现行有效','现行','部分修改') or not present(v.get('效力依据'))
            or re.search('未见|未发现|未找到|未检得|征求意见',_trace_val(v,'效力依据'))
            or not start or start>day or (v.get('届满') and (not stop or stop<day))
            or not n['条款仍适用']):mistakes.append('核对适用条款、效力依据及施行期间')
        if n['动作']!='原始':mistakes.append('请另核政策变动后的条款版本')
        n.update(施行=_trace_val(v,'施行'),届满=_trace_val(v,'届满'),政策状态=_trace_val(v,'状态'))
    else:
        area=n['实施地区']
        if not all(present(n[k]) for k in (*_trace_dims,'项目名称','标包')) or not re.fullmatch('[0-9]{4}',n['年度']):
            mistakes.append('缺项目号、项目名称、采购人、实施地区、年度或标包')
        if typ in ('资金','预算') and n['动作']=='原始' and n['金额性质']!=('资金下达' if typ=='资金' else '财政预算'):
            mistakes.append('须核实归属该项目的财政金额口径')
        if area!='国家' and area not in _catalog_routes()[0]:mistakes.append('实施地区须核到区划底册完整路径')
        if n['发文地区']!='国家' and not (area+'/').startswith(n['发文地区']+'/'):
            mistakes.append('跨区项目需核实归属依据')
        if typ not in _tender_types and n['动作']!='原始' and not (typ=='预算' and n['动作']=='调整'):
            mistakes.append('资金或预算变动需单独复核')
    vid=(n['来源批次'],n['版本号'])
    if vid not in cache:
        errors=evidence_issues(root,v,'文件版本')
        if not count(v.get('应取附件数')) or v.get('应取附件数')!=len(att):errors.append('附件清单及应取数量未核齐')
        for a in att:
            errors.extend(evidence_issues(root,a,'附件'))
            if a.get('状态')!='已核' or not validurl(a.get('链接')):errors.append('附件状态待核')
        cache[vid]=errors
    mistakes.extend(cache[vid])
    bound=next((a for a in att if a['附件号']==c.get('附件号')),None)
    if c.get('附件号') and not bound:mistakes.append('条款未能定位到本版本附件')
    source=bound or v
    link=source.get('链接') or v.get('原文链接')
    url=urlsplit(link) if validurl(link) else None
    if not url or '\\' in url.netloc or not (url.hostname.endswith('.gov.cn') or n['主体官网已核']):
        mistakes.append('需核对官方发布载体及原文地址')
    if typ in _tender_types:mistakes.extend(_tender_issues(dict(n,链接=link)))
    if typ!='政策' and n['动作'] not in _tender_stop and n['金额'] and n['金额性质'] not in _money_roles.get(typ,{}):
        mistakes.append('金额性质与阶段不符或为背景金额')
    n.update(链接=url._replace(query='',fragment='').geturl() if url and '\\' not in url.netloc else '',
             原件摘要=_trace_val(source,'摘要值'),附件号=_trace_val(c,'附件号'),已核=not mistakes,问题=sorted(set(mistakes)))
    return n


def _trace_code(code,s):
    return present(code) and re.search(r'(?<![A-Za-z0-9_-])'+re.escape(code)+r'(?![A-Za-z0-9_-])',s)


def _trace_edge(e,a,b,day):
    rel=e['关系']
    issues=_trace_review(dict(e,日期=b['日期']),day,'关联已核')
    if not (a['已核'] and b['已核']):issues.append('上游或下游证据待核')
    if (_trace_date(e['核验日']) or date.min)<max(_trace_date(t['核验日']) or date.min for t in (a,b)):issues.append('关系早于端点复核，须重新确认')
    if a['节点号']==b['节点号'] or a['日期']>b['日期']:issues.append('自引或日期倒置')
    if not present(e['定位']) or e['定位']!=b['定位'] or not present(e['原文短摘']) or e['原文短摘'] not in b['原文短摘']:
        issues.append('缺下游原文的逐字引证及对应定位')
    if not _trace_code(a['业务编号'],e['原文短摘']):issues.append('下游引证未明确上游业务编号')
    if e['跨号依据'] and e['跨号依据'] not in e['原文短摘']:issues.append('跨号依据未落到引证原文')
    left,right=a['类型'],b['类型']
    if left=='政策':
        if a.get('施行','')>b['日期'] or (a.get('届满') and a['届满']<b['日期']):issues.append('上游政策在引用日不适用')
        target=b['发文地区'] if right=='政策' else b['实施地区']
        if a['发文地区']!='国家' and not (target+'/').startswith(a['发文地区']+'/'):issues.append('政策发文地不覆盖下游范围')
        if right=='政策' and a['业务编号']==b['业务编号']:issues.append('须区分同文版本与上下位政策')
    elif _trace_group(a)!=_trace_group(b):issues.append('项目、地域、采购人或年度不一致')
    if left!='政策' and a['轮次'] and b['轮次'] and a['轮次']!=b['轮次'] and rel!='重招':issues.append('非重招关联轮次不一致')
    if left in _tender_types and right in _tender_types:
        issues.extend(_tender_check(a,b,e))
    elif rel=='预算调整':
        if (left!='预算' or right!='预算' or b['动作']!='调整' or b['金额性质']!='调整后预算'
            or a['标包']!=b['标包'] or a['轮次']!=b['轮次']):issues.append('预算调整范围或金额性质不一致')
    elif rel!=_trace_next.get((left,right)) or b['动作']!='原始':issues.append('阶段、方向或动作不匹配')
    elif left!='政策' and a['标包'] not in ('项目整体',b['标包']):issues.append('预算或资金的标包不匹配')
    return dict(e,已核=not issues,问题=sorted(set(issues)))


def _trace_graph(nodes,edges):
    """Block superseded paths, conflicting procurement/budget claims and cyclic dependencies."""
    from collections import defaultdict,deque
    incoming=defaultdict(list); outgoing=defaultdict(list)
    def block(e,reason):
        e['已核']=False;e['问题'].append(reason)
    for e in edges:
        if e['已核']:
            outgoing[e['上游']].append(e);incoming[e['下游']].append(e)
    for key,es in incoming.items():
        if len(es)>1 and nodes[key]['类型'] in (*_tender_types,'预算') and (nodes[key]['类型']!='预算' or
            any(e['关系']=='预算调整' for e in es)):
            for e in es:block(e,'多个前件指向同一阶段，需区分资金、包和变更')
    for key,es in outgoing.items():
        if len(es)<2:continue
        changes=[e for e in es if e['关系'] in _trace_change]
        if changes:
            for e in es:
                if e not in changes or len(changes)>1:block(e,'原版本发生变动，须从最新有效版本重建后续关联')
        elif nodes[key]['类型'] in _tender_types:
            lots={nodes[e['下游']]['标包'] for e in es}
            if nodes[key]['标包']!='项目整体' or len(lots)!=len(es) or '未分包' in lots:
                for e in es:block(e,'同一采购阶段有多个冲突去向')
    indeg={key:sum(e['已核'] for e in incoming[key]) for key in nodes}
    queue=deque(k for k,d in indeg.items() if not d)
    order=[]
    while queue:
        k=queue.popleft();order.append(k)
        for e in outgoing[k]:
            if e['已核']:
                dest=e['下游'];indeg[dest]-=1
                if not indeg[dest]:queue.append(dest)
    for e in edges:
        if e['已核'] and indeg[e['上游']]:block(e,'循环引用或依赖循环，须核对时序')
    return order+[k for k,v in indeg.items() if v]


_trace_find={
    '资金':('项目资金下达依据','查财政部门指标下达文件、分配表及项目行，核对政策文号'),
    '预算':('预算来源','查预算公开、项目支出绩效目标表及调整批复，核到指标编号和归属'),
    '意向':('财政预算对应关系','在部门预算及采购意向中交叉核对年度、采购人、项目编码和资金来源'),
    '招标':('意向或变更前件','查采购意向、采购公告及更正，确认采购编号、标包、轮次与前件'),
    '结果':('招标或变更前件','按采购编号、包号查招标文件、开标日期及结果变更'),
    '合同':('成交或变更前件','查结果公告及变更，核对成交供应商、合同编号和对应标包')}


def _trace_projects(nodes,edges,order,money,lots,gap):
    """Each conclusion is supported by one directed path. Never union disconnected stage flags."""
    from collections import defaultdict
    parents=defaultdict(list); neighbors=defaultdict(set); groups=defaultdict(list)
    for e in edges:
        a,b=e['上游'],e['下游']
        if nodes[a]['类型']=='政策':neighbors[b].add(a)
        if e['已核']:parents[b].append(a)
    path={}; score={}
    for k in order:
        n=nodes[k];typ=n['类型']
        if typ!='政策':
            key=_trace_group(n) if all(map(present,_trace_group(n))) else (k,)
            groups[key].append(k)
        if typ in _trace_find and not parents[k]:
            issue,action=_trace_find[typ]
            gap(k,'缺'+issue,action)
        if typ=='预算' and parents[k] and all(nodes[a]['类型']=='政策' for a in parents[k]):
            gap(k,'未关联专项资金下达件','核实自有预算或专项来源。有政策依据也不能推断收到专项拨款')
        if not n['已核']:continue
        prev=max((a for a in parents[k] if a in score),key=lambda x:(score[x][0].bit_count(),score[x][0]&1,score[x][1],x),default=None)
        path[k]=prev
        bits=score[prev][0] if prev else 0
        # A failed round remains visible, but cannot count as a positive result for a retender.
        if n['动作'] in _tender_stop:bits&=~(32|64)
        else:bits|={'政策':1,'资金':2,'预算':4,'意向':8,'招标':16,'结果':32,'合同':64}.get(typ,0)
        score[k]=(bits,(score[prev][1] if prev else 0)+1)
    reached=set(); projects=[]; trails=[]
    last={l['节点号']:l for l in lots}
    money_bad={k for r in money['提示'] if r['代码']!='口径排除' for k in r['节点号'].split('|')}
    for _,keys in sorted(groups.items(),key=lambda item:(-len(item[1]),item[0])):
        focus=set(keys);todo=list(keys)
        while todo:
            for a in neighbors[todo.pop()]:
                if a not in focus:focus.add(a);todo.append(a)
        reached.update(focus)
        good=set()
        for k in focus:
            good.update(parents[k])
            if parents[k]:good.add(k)
        representative=nodes[keys[0]]
        info={k:representative[k] for k in (*_trace_dims,'项目名称')}
        summaries=[];actions=[]
        for terminal in keys:
            if terminal not in last:continue
            lot=last[terminal];n=nodes[terminal]
            trail=[];k=terminal
            while k:
                trail.append(k);k=path.get(k)
            trail.reverse()
            bits=score.get(terminal,(0,0))[0]
            if lot['状态']=='待核':state='采购链待核'
            elif n['动作'] in _tender_stop:state='本轮已'+n['动作']
            elif bits&63==63:state='政策经专项、预算至'+n['类型']+'有据'
            elif bits&61==61:state='政策经预算至'+n['类型']+'有据，专项来源待核'
            elif bits&60==60:state='预算至'+n['类型']+'有据，上游待核'
            elif bits&31==31:state='政策至招标有据，待查结果'
            elif bits&12==12:state='预算至'+n['类型']+'有据，链条待补'
            else:state='上游待补'
            if money_bad.intersection(trail):state+='，金额待核'
            label=n['标包']+' 第'+n['轮次']+'轮'
            summaries.append(label+' '+state)
            actions.append(label+' '+lot['下一步'])
            trails.append(dict(**info,标包=n['标包'],轮次=n['轮次'],末节点=terminal,节点路径=trail,
                               政策层级=[nodes[t]['发文层级'] for t in trail if nodes[t]['类型']=='政策'],
                               路径说明=' → '.join(nodes[t]['业务编号']+'（'+nodes[t]['类型']+'）' for t in trail),
                               穿透状态=state,下一步=lot['下一步']))
            if lot['复核原因']:gap(terminal,lot['复核原因'],lot['下一步'])
        projects.append(dict(**info,节点号=sorted(focus),已核节点号=sorted(good),
                             穿透状态=' / '.join(summaries) or '待补采购链',
                             下一步=' / '.join(actions) or '查项目预算及采购意向，核对是否进入采购程序'))
        if not summaries:gap(keys[0],'缺采购阶段证据','核项目支出绩效目标、政府采购预算与采购意向，不能直接认定采购')
    rest=sorted(set(nodes)-reached)
    if rest:
        projects.append(dict(项目号='',项目名称='未关联项目的政策条款',采购人='',实施地区='',年度='',
                             节点号=rest,已核节点号=sorted({i for k in rest for a in parents[k] for i in (k,a)}),
                             穿透状态='仅政策背景',下一步='查实施清单和财政依据，未见项目归属前不推算资金'))
    return projects,trails


def _trace_scan(prepared,ctx,idx,day):
    if type(idx.get('虚构示例'))!=bool or set(idx)!=set(prepared) or any(idx[k]!=prepared[k] for k in ('格式','源快照','虚构示例')):
        raise ValueError('索引版本、样例标志或源快照不匹配，请重新生成索引再逐条复核')
    entries=_trace_rows(idx,'节点','节点号')
    if set(entries)!=set(ctx):raise ValueError('须保留全部来源节点，不能增加或删除节点')
    nodes={};edges=[];cache={};gaps={}
    def gap(obj,issue,action):
        key='G'+digest([obj,issue])
        n=nodes.get(obj,{})
        terms=' '.join(dict.fromkeys(n[k] for k in ('采购人','项目名称','业务编号','年度') if present(n.get(k))))
        gaps[key]=dict(缺口号=key,对象=obj,问题=issue,下一步=action,检索锚点=terms,状态='待核')
    for key in sorted(entries):
        entry=entries[key]
        base,root,v,*_=ctx[key]
        if base['日期'] and base['日期']!=entry['日期']:raise ValueError('请保留原始日期，不能移动基准日边界')
        if any((_trace_date(d) or date.min)>day for d in (entry['日期'],base['日期'],v.get('公布'),v.get('网页发布'))):continue
        n=nodes[key]=_trace_node(entry,ctx[key],day,cache)
        if not n['已核']:gap(key,'、'.join(n['问题']),'核对源件、附件行列、日期与主体，依据原文补全复核记录')
    schema=_trace_new_edge('','','','');pairs=set()
    for key,e in sorted(_trace_rows(idx,'关联','关联号').items()):
        if set(e)!=set(schema) or any(type(e[k])!=type(schema[k]) for k in schema):
            raise ValueError('请按模板填写关联字段和确认布尔值')
        a,b=e['上游'],e['下游']
        if a not in entries or b not in entries:raise ValueError('关联指向不存在的节点')
        if key!='L'+digest([a,b,e['关系']]) and not re.fullmatch(r'M-[A-Za-z0-9_-]{1,48}',key):raise ValueError('自建关联请用 M- 加唯一编号')
        if (a,b) in pairs:raise ValueError('同一有向关联重复，须先核清关系')
        pairs.add((a,b))
        if a in nodes and b in nodes:edges.append(_trace_edge(e,nodes[a],nodes[b],day))
    order=_trace_graph(nodes,edges)
    for e in edges:
        if not e['已核']:gap(e['关联号'],'、'.join(e['问题']),'查下游原文，核上游编号、发生顺序和范围，缺明示依据时保留断点')
    ns=list(nodes.values())
    money=_money_reconcile(ns,edges)
    lots=_tender_status(ns,edges,day)
    for r in money['提示']:
        if r['代码']!='口径排除':
            for k in r['节点号'].split('|'):gap(k,r['代码']+' '+r['说明'],'分开核财政额度、限价、成交与合同金额，回查原件及变更')
    projects,trails=_trace_projects(nodes,edges,order,money,lots,gap)
    return dict(格式=_trace_schema,虚构示例=idx['虚构示例'],基准日=day.isoformat(),源快照=idx['源快照'],
                节点=ns,关联=edges,项目=projects,穿透路径=trails,金额=money,标包=lots,缺口=list(gaps.values()),
                时间排除数=len(entries)-len(nodes),说明='已核仅表示本地证据及录入的复核声明满足规则。每条展示路径选一条有据主线，其余见关联表。各阶段金额互不相加，不代表付款、验收或可投金额。')


def _trace_demo(folder):
    """Synthetic documents for an offline, reproducible two-batch review."""
    import copy
    areas=['国家','浙江省','浙江省/绍兴市','浙江省/绍兴市/上虞区']
    names=['政策与财政','采购公告']
    paths=[folder/name for name in names]
    data=[]
    for root in paths:
        (root/'evidence').mkdir(parents=True)
        data.append(dict(虚构示例=True,范围号='DEMO-'+root.name,**{k:[] for k in FIELDS}))
    examples=[
        ('政策','DEMO-N','01-02','国家场景指引','', '', '',0),
        ('政策','DEMO-P','01-04','省级配套办法','DEMO-N', '', '',1),
        ('政策','DEMO-C','01-05','市级实施意见','DEMO-P', '', '',2),
        ('政策','DEMO-D','01-06','区级应用方案','DEMO-C', '', '',3),
        ('资金','ZJ-01','01-10','专项指标下达','DEMO-D','120','资金下达',1),
        ('预算','YS-01','01-12','年度项目支出预算','ZJ-01','200','财政预算',3),
        ('预算','YS-02','01-20','预算调整批复','YS-01','180','调整后预算',3),
        ('意向','YX-01','02-03','采购意向','YS-02','180','意向金额',3),
        ('招标','CG-01','03-03','公开招标公告','YX-01','110','最高限价',3),
        ('招标','CG-01','03-03','公开招标公告','YX-01','70','最高限价',3),
        ('结果','CG-01','04-08','中标结果公告','CG-01','105','中标金额',3),
        ('合同','CG-01','04-21','合同公告','CG-01','105','合同金额',3),
        ('意向','YX-09','04-23','另一单位同名意向','','80','意向金额',3)]
    plan=[]
    for i,(typ,code,dt,title,prev,amount,role,level) in enumerate(examples):
        j=int(i>=7);d=data[j];root=paths[j]
        seq=str(len(d['文件版本'])+1)
        vid='V'+seq;cid='CL'+seq
        lot='包二' if i==9 else '包一' if i in (8,10,11) else '项目整体'
        loc='第'+seq+'段 '+lot
        when='2030-'+dt
        project='虚构低空巡检服务'
        buyer='虚构乙单位' if i==12 else '虚构甲单位'
        short='虚构演练 '+(buyer+' '+project+' ' if typ!='政策' else '')+title+' '+code
        if prev:short+=' 承接 '+prev
        if i==3:short+='，奖补上限500万元'
        if amount:short+='，'+lot+' '+role+amount+'万元'
        if i>=10 and i<12:short+='，供应商为虚构承接单位'
        doc='虚构演练文件，禁止用于调研或归档。\n'+loc+'\n'+short+'\n'
        rel='evidence/'+vid+'.txt'
        (root/rel).write_bytes(doc.encode('utf-8'))
        facts=file_facts(root,rel)
        v=dict(版本号=vid,文件号='F'+seq,标题='【虚构】'+title+' '+lot,发文地区=areas[level],地区=areas[level],
               发文层级=_CAT_LVL[level],制发机关='虚构编制单位',本件文号=code,公布=when,施行=when,
               状态='现行有效',效力依据='仅供演练的适用条款',原件定位=loc,正文='完整',应取附件数=0,
               原文链接='https://demo.example.invalid/'+str(j)+'/'+vid,主体官网已核=True,原件路径=rel,
               摘要值=facts['摘要值'],大小=facts['大小'])
        d['文件版本'].append(v)
        d['条款'].append(dict(条款号=cid,版本号=vid,位置=loc,原文短摘=short))
        if i>3:
            record=dict(条款号=cid,项目号='DEMO-01',项目名称=project,采购人=buyer,年度='2030',实施地区=areas[3],
                        业务编号=code,阶段='预算调整' if i==6 else typ,日期=when,标包=lot,轮次='1',
                        金额=amount,单位='万元',金额性质=role,币种='人民币')
            if i in (8,9):record.update(采购方式='公开招标',截止日='2030-04-01' if i==8 else '2030-05-12')
            if i in (10,11):record['供应商']='虚构承接单位'
            if j:d['项目事件'].append(dict(record,事件号='E'+seq))
            else:d['资金批次'].append(dict(record,记录号='M'+seq))
        plan.append((j,vid))
    for p,d in zip(paths,data):write(p/'results.json',d)
    base,ctx=_trace_prepare(paths);idx=copy.deepcopy(base)
    mapping={(paths.index(ctx[n['节点号']][1]),n['版本号']):n for n in idx['节点']}
    items=[mapping[k] for k in plan]
    for i,n in enumerate(items):
        n.update(原文已核=True,主体已核=True,范围已核=True,条款仍适用=True,复核人='虚构演练员',核验日=n['日期'])
        if i==3:n.update(金额='500',单位='万元',币种='人民币',金额性质='奖补上限')
    idx['关联']=[]
    for i,parent in enumerate([-1,0,1,2,3,4,5,6,7,7,8,10,-1]):
        if parent<0:continue
        a,b=items[parent],items[i]
        rel='预算调整' if i==6 else _trace_next[a['类型'],b['类型']]
        e=_trace_new_edge(a['节点号'],b['节点号'],rel,'虚构演练')
        e.update(复核人='虚构演练员',核验日=b['日期'],关联已核=True,定位=b['定位'],原文短摘=b['原文短摘'],
                 跨号依据=b['原文短摘'] if i in (8,9) else '')
        idx['关联'].append(e)
    return base,ctx,idx


def _trace_save(out,report):
    write(out/'穿透报告.json',report)
    with (out/'政策资金穿透.html').open('x',encoding='utf-8') as f:f.write(_flowview_html(report))
    def val(x):
        if isinstance(x,list):return ' | '.join(x)
        if type(x)==bool:return '是' if x else '否'
        return x
    tables=[('项目总览','项目','项目号 项目名称 采购人 实施地区 年度 穿透状态 下一步 节点号 已核节点号'),
            ('穿透路径','穿透路径','项目号 项目名称 采购人 实施地区 年度 标包 轮次 穿透状态 政策层级 路径说明 节点路径 下一步'),
            ('证据节点','节点','节点号 类型 已核 标题 业务编号 项目号 发文地区 发文层级 日期 原文短摘 定位 原件摘要 问题'),
            ('证据关联','关联','关联号 上游 下游 关系 已核 原文短摘 定位 问题'),
            ('标包跟踪','标包','节点号 项目号 项目名称 采购人 实施地区 年度 标包 轮次 业务编号 状态 截止日 供应商 下一步 复核原因'),
            ('补证清单','缺口','缺口号 对象 问题 检索锚点 下一步 状态'),
            ('金额明细','明细','节点号 项目号 业务编号 标包 轮次 金额性质 金额 单位 金额元 处理 说明'),
            ('阶段金额','汇总','项目号 项目名称 实施地区 采购人 年度 轮次 阶段 金额性质 金额元 取值范围 状态 节点号'),
            ('金额提示','提示','项目号 节点号 代码 说明')]
    for title,key,fields in tables:
        rows=(report if key in report else report['金额'])[key]
        cols=list(dict.fromkeys(fields.split()+[k for r in rows for k in r]))
        _catalog_csv(out/(title+'.csv'),['虚构示例','基准日',*cols],
                     ([val(report['虚构示例']),report['基准日'],*[val(r.get(k)) for k in cols]] for r in rows))


def _trace_run(a):
    mode=a.trace_cmd
    if mode=='selftest':
        with tempfile.TemporaryDirectory() as tmp:
            base,ctx,idx=_trace_demo(Path(tmp))
            r=_trace_scan(base,ctx,idx,date(2030,5,1))
            _board_check(sum(x['已核'] for x in r['关联'])==11 and
                         {x['金额元'] for x in r['金额']['汇总'] if x['金额性质']=='财政预算'}=={'1800000.00'} and
                         any('政策经专项' in p['穿透状态'] and len(p['政策层级'])==4 for p in r['穿透路径']) and
                         {x['状态'] for x in r['标包']}=={'合同跟踪','意向跟踪','招标窗口待核'},'资金采购样例异常')
            idx['关联'][4]['关联已核']=False
            broken=_trace_scan(base,ctx,idx,date(2030,5,1))
            _board_check(not any('政策经专项' in p['穿透状态'] for p in broken['穿透路径']),'断链误判')
        return {'虚构示例':True,'穿透自检':'通过','实证核验':False}
    out=a.out
    if out.exists() or out.is_symlink():raise ValueError('请使用不存在的新输出目录')
    day=_trace_date(getattr(a,'as_of',None))
    if mode!='prepare' and not day:raise ValueError('请指定有效基准日 YYYY-MM-DD')
    if mode=='demo':
        out.mkdir(parents=True)
        base,ctx,idx=_trace_demo(out/'演练批次')
    else:
        for p in a.batches:
            if out.resolve().is_relative_to((p if p.is_dir() else p.parent).resolve()):
                raise ValueError('输出应独立于原始批次')
        base,ctx=_trace_prepare(a.batches)
        idx=read(a.index) if getattr(a,'index',None) else base
    if mode=='prepare':
        out.mkdir(parents=True)
        write(out/'穿透索引.json',base)
        return dict(目录=str(out),节点数=len(ctx),候选关联=len(base['关联']),虚构示例=base['虚构示例'],说明='未核证，按原件补录与复核后运行 trace scan')
    report=_trace_scan(base,ctx,idx,day)
    if mode!='demo':out.mkdir(parents=True)
    write(out/'穿透索引.json',idx)
    _trace_save(out,report)
    return dict(目录=str(out),虚构示例=report['虚构示例'],基准日=report['基准日'],节点数=len(report['节点']),
                已核节点=sum(n['已核'] for n in report['节点']),已核关联=sum(e['已核'] for e in report['关联']),
                标包跟踪=len(report['标包']),金额提示=len(report['金额']['提示']),缺口数=len(report['缺口']),
                时间排除数=report['时间排除数'],说明=report['说明'])
