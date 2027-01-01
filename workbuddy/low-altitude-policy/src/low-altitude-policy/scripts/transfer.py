# Only the receiving area's own registered entries may be reordered.
@lru_cache(maxsize=1)
def _transfer_portals():
    result=set()
    for line in (REF/'sources.md').read_text(encoding='utf-8').splitlines():
        if line.startswith(('| 省级门户 |','| 浙江地市 |')):
            typ,name,url,*_=[v.strip() for v in line.strip('|').split('|')]
            zone='浙江省/'+name if typ=='浙江地市' else name
            if _learn_allowed(url):result.add((zone,url))
    return frozenset(result)


def _transfer_collect(areas,state,rows,today,target,groups,demo):
    choices={k:t for _,k,t in _CAT_GAPS if k!='其他'}
    catalog={} if demo else _catalog_nav()
    team=state['导航']
    blocked={};no_builtin=set()
    for (z,g,url),item in team.items():
        if item['状态']=='停用':
            blocked.setdefault((z,g),set()).add(url)
            if item.get('来源类别')=='门户' and urlsplit(url).path=='/':no_builtin.add((z,g))
    def blocked_url(z,g,url):
        for prefix in (z,*('/'.join(z.split('/')[:i]) for i in range(1,z.count('/')+1))):
            for key in ((prefix,g),(prefix,'通用')):
                if any(url==u or url.startswith(u.rstrip('/')+'/') for u in blocked.get(key,())):
                    return True
        return False
    def registered(z,g,url):
        if blocked_url(z,g,url):return
        for key in ((z,g,url),(z,'通用',url)):
            if key in team:
                row=team[key]
                day=iso(row.get('复核日期'))
                if row['状态']=='启用' and day and 0<=(today-day).days<=90:return row['来源类别']
                return
        if (z,g) in no_builtin or (z,'通用') in no_builtin:return
        for key in ((z,g,url),(z,'通用',url)):
            if key in catalog:return catalog[key]['来源类别']
        if not demo and (z,url) in _transfer_portals():return '门户'
    keys={};fingerprints={};hosts={};limited=set();excluded=Counter()
    # Reject copies relabelled by area, crawls sharing an address, and proxy block pages.
    for row in rows:
        z,g,u,h=(row[k] for k in ('地区','检索组','入口网址','证据摘要'))
        day=row['观察日']
        if not 0<=(today-iso(day)).days<30:
            excluded['超过30日']+=1
            continue
        if row['信号']=='暂缓' and iso(day)==today:limited.add(urlsplit(u).hostname)
        if fingerprints.setdefault(h,z)!=z:fingerprints[h]=None
        host=urlsplit(u).hostname
        if hosts.setdefault(host,z)!=z:hosts[host]=None
        if z not in areas or z==target or areas[z][1]!=areas[target][1] or g not in groups or g=='通用':
            excluded['非其他同级同组']+=1
            continue
        keys.setdefault((z,g,u),[]).append(row)
    votes={}
    for (z,g,u),observed in sorted(keys.items()):
        host=urlsplit(u).hostname;kind=registered(z,g,u)
        if kind not in choices:
            excluded['未核来源或已停用']+=len(observed)
            continue
        if (host in limited or hosts[host]!=z or
            any(r['信号'] not in ('边界候选','列表可读') for r in observed)):
            excluded['共享站点或存在受阻等不稳定信号']+=len(observed)
            continue
        # A day and a response hash can each count at most once per donor.
        days=set();proof=set();used=[]
        for r in sorted(observed,key=lambda t:(t['观察日'],t['反馈号']),reverse=True):
            d=r['观察日'];h=r['证据摘要']
            if d in days or h in proof or fingerprints[h]!=z:continue
            days.add(d);proof.add(h);used.append(r['反馈号'])
        if len(days)<2 or (today-iso(max(days))).days>13:
            excluded['独立样本不足或近期无复核']+=len(observed)
            continue
        code=areas[z][0]
        # Each administrative area may cast one vote per subject and type.
        v=votes.setdefault((g,kind),{})
        picked=dict(来源代码=code,有效日=len(days),最近观察=max(days),反馈号=used[:3])
        if code not in v or (len(days),max(days))>(v[code]['有效日'],v[code]['最近观察']):
            v[code]=picked
    return votes,dict(sorted(excluded.items())),choices,limited


def _transfer_ready(navigation,state,rows,today,demo=False):
    """rows come from _learn_merge. Navigation has already applied local feedback and stops."""
    if demo:
        areas={'示例省/'+n+'市':('990'+str(i)+'00',2) for i,n in enumerate('甲乙丙',1)}
    else:
        data,paths=_catalog(2026)
        areas={paths[c]:(c,v[2]) for c,v in data.items() if c not in _CAT_OUT}
    area=navigation['地区']
    if area not in areas:return navigation
    _board_check('跨区经验' not in navigation,'请使用本轮属地导航，不得重复叠加跨区建议')
    code,level=areas[area]
    groups={r['检索组'] for r in navigation['路线']}
    votes,excluded,topics,limited=_transfer_collect(areas,state,rows,today,area,groups,demo)
    terms=_guide_terms()
    stats=dict(地区代码=code,层级=_CAT_LVL[level],区划年份=2026,评估日=today.isoformat(),虚构示例=demo,
               按记录排除=excluded,同级来源地区数=len({z for v in votes.values() for z in v}),
               经验组数=len(votes),可借鉴组数=0,加分入口数=0,次序变化数=0,本地补查词数=0,
               新增入口=0,允许据此结案=False,允许自动维护=False,允许自动派单=False,总表已更改=False)
    result={**navigation,'跨区经验':stats,'路线':[]}
    for r in navigation['路线']:
        group=r['检索组']
        local=[dict(s) for s in r['本级入口']]
        tips=[]
        avoid=_learn_stopped(state,area,group)
        def eligible(s):
            return (s['状态']=='候选' and not s.get('探索位') and not s.get('近90天观测日') and
                    not s.get('近期同组失败') and not s.get('已验收同站原件') and
                    not s.get('最早复查日') and not s.get('最近信号') and
                    urlsplit(s['入口']).hostname not in limited and
                    not any(s['入口']==p or s['入口'].startswith(p.rstrip('/')+'/') for p in avoid))
        for (g,kind),sources in sorted(votes.items()):
            if g!=group:continue
            matched=sum(z[:2]==code[:2] for z in sources)
            trusted=len(sources)>=2
            if trusted:stats['可借鉴组数']+=1
            bonus=min(4,len(sources)+int(bool(matched))) if trusted else 0
            candidates=[s for s in local if s['类别']==kind or
                        kind=='门户' and s['类别'] not in _GUIDE_TYPES and (area,s['入口']) in _transfer_portals()]
            adapted=[s for s in candidates if eligible(s)] if bonus else []
            # Never transfer a URL, query excerpt, identifier, deadline, quality score or gap closure.
            suggestion=''
            if not trusted:action='单地区样本，仅留待复核'
            elif adapted:
                action='优先核对属地同类入口'
                for s in adapted:
                    s['跨区加分']=bonus
                    s['试查排序分']=s['排序分']+bonus
                    stats['加分入口数']+=1
            elif not candidates and not avoid and not r.get('限流暂缓入口'):
                action='先发现属地栏目'
                suggestion=' '.join([area.replace('/',' '),terms[g][0],kind,topics[kind]])
                stats['本地补查词数']+=1
            else:action='沿用本地核查与访问限制'
            tips.append(dict(来源类别=kind,同级地区数=len(sources),同省地区数=matched,
                             样本=[sources[z] for z in sorted(sources)[:8]],建议=action,
                             已加分入口数=len(adapted),属地检索词=suggestion))
        if any(s.get('跨区加分') for s in local):
            slots=[i for i,s in enumerate(local) if eligible(s)]
            # Keep fixed seats for verified, failed, throttled, locally observed and exploratory entries.
            # Cold entries may only change places within their original priority band.
            for priority in ('P0','P1','P2'):
                places=[i for i in slots if local[i]['优先级']==priority]
                order=sorted((local[i] for i in places),key=lambda s:-s.get('试查排序分',s['排序分']))
                if not any(s.get('探索位') for s in local) and len(order)>1 and order[0].get('跨区加分'):
                    other=[s for s in order if not s.get('跨区加分')]
                    if other:
                        trial=other[today.toordinal()%len(other)]
                        order.remove(trial);order.insert(1,trial)
                        trial['探索位']=True
                for i,s in zip(places,order):local[i]=s
        stats['次序变化数']+=sum(a['入口']!=b['入口'] for a,b in zip(local,r['本级入口']))
        result['路线'].append({**r,'本级入口':local,'跨区建议':tips})
    return result


def _transfer_apply(navigation,state,feedback,as_of=None):
    today=_transfer_day(as_of)
    rows,_=_learn_merge(_learn_files([_pulse_path(p) for p in feedback]),today)
    if '排序日期' not in navigation:
        navigation=_learn_adjust(navigation,state,_learn_index(rows,today),today)
    return _transfer_ready(navigation,state,rows,today)


def _transfer_day(as_of):
    now=_board_time().date()
    today=iso(as_of) if as_of is not None else now
    _board_check(today and today<=now,'跨区经验评估日须为不晚于今天的公历日期')
    return today


def _transfer_demo():
    state=dict(导航={},导航头='')
    events=[];today=date(2026,12,31)
    for tag,label in (('a','甲'),('b','乙')):
        url='https://'+tag+'.example.invalid/'
        z='示例省/'+label+'市'
        state['导航'][z,'通用',url]=dict(状态='启用',来源类别='财政',复核日期='2026-12-15')
        events.extend(_learn_row(z,'Q-E06',url,day,'列表可读',_fp([tag,day]),'演练')
                      for day in ('2026-12-29','2026-12-30'))
    entries=[dict(入口='https://c.example.invalid/'+str(n),类别=k,状态='候选',优先级='P1',排序分=6)
             for n,k in enumerate(('政策库','门户','财政'))]
    nav=dict(地区='示例省/丙市',路线=[dict(检索组='Q-E06',本级入口=entries,上级站群导航=[])])
    return _transfer_ready(nav,state,events,today,True)


def _transfer_run(a):
    _board_check(a.action in ('selftest','plan','demo'),'跨区复用操作不符')
    if a.action!='plan':
        plan=_transfer_demo()
        choices=plan['路线'][0]['本级入口']
        _board_check(plan['跨区经验']['同级来源地区数']==2 and choices[0]['类别']=='财政' and
                     choices[1].get('探索位') and all('c.example.invalid/' in x['入口'] for x in choices),
                     '跨区经验自检未通过')
        if a.action=='selftest':return dict(状态='通过',虚构示例=True,已联网=False,允许据此结案=False)
    else:
        day=_transfer_day(getattr(a,'as_of',None))
        area=_catalog(2026)[1].get(a.code)
        _board_check(area and a.code not in _CAT_OUT|{_CAT_ROOT} and a.group in _guide_terms()
                     and a.group!='通用','请指定内地省市县代码及具体检索组')
        state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
        rows,counts=_learn_merge(_learn_files([_pulse_path(p) for p in a.feedback]),day)
        base=_learn_adjust(_guide_plan(state,area,[a.group]),state,_learn_index(rows,day),day)
        plan=_transfer_ready({**base,'反馈统计':counts},state,rows,day)
    plan.update(虚构示例=a.action!='plan',允许据此结案=False,允许自动维护=False,已参考团队总表=False,
                执行要求='仅离线预览。先核对任务范围、最新团队停用、限流与实际属地入口。')
    out=_pulse_path(a.out);out.mkdir(parents=True,exist_ok=False)
    write(out/'跨区复用路线.json',plan)
    write(out/'复用诊断.json',plan['跨区经验'])
    _catalog_csv(out/'属地补查建议.csv','检索组 来源类别 同级地区数 同省地区数 已加分入口数 建议 属地检索词'.split(),
                 ([r['检索组'],t['来源类别'],t['同级地区数'],t['同省地区数'],t['已加分入口数'],t['建议'],t['属地检索词']]
                  for r in plan['路线'] for t in r['跨区建议']))
    return {**plan['跨区经验'],'已参考团队总表':False,'目录':str(out)}
