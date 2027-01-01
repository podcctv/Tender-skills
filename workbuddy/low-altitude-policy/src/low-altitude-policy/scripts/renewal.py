# Local procurement reminders. Dates represent calendar days, never admission to a tender.
_renewal_schema='policy-renewal-1'
_renewal_order={'意向':0,'公示':1,'采购':2,'结果':3,'合同':4,'续签':5,'更正':6,'终止':7}
_renewal_levels={'P0':0,'P1':1,'待核':2,'P2':3}


def _renewal_day(value):
    from datetime import date
    if isinstance(value,str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',value):
        try:return date.fromisoformat(value)
        except ValueError:pass
    return None


def _renewal_month(start,months):
    """Calendar-month reference point. Clamp only the final month, never chain approximations."""
    from calendar import monthrange
    if start is None or type(months) is not int or not 1<=months<=1200:return None
    year,month=divmod(start.year*12+start.month-1+months,12)
    if year>9999:return None
    return start.replace(year=year,month=month+1,day=min(start.day,monthrange(year,month+1)[1]))


def _renewal_follow(row,day,reason):
    from datetime import timedelta
    def mark(level,kind,source,action,target=None,next_days=None,signal=''):
        diff=(target-day).days if target else None
        nxt=target-timedelta(days=next_days) if next_days is not None else None
        return dict(级别=level,类别=kind,日期=target.isoformat() if target else '',剩余天数=diff,
                    依据=source,下一步=action,下一提醒日=nxt.isoformat() if nxt else '',提醒节点=signal)
    def hold(label,note):
        return mark('待核',label,note,'复核原件及后续变更，核清前不采用旧期限')
    stage=row['stage']
    if reason:return hold('证据待核',reason)
    if stage=='终止':return hold('终止复核','已有终止公告，先核涉及范围与重新采购公告')
    if stage=='更正':return hold('更正复核','存在更正公告，核实更正内容、涉及标包与新期限')
    if stage in ('合同','续签'):
        start,end=_renewal_day(row.get('start')),_renewal_day(row.get('end'))
        months=row.get('months')
        if ((row.get('start') not in (None,'') and not start) or
            (row.get('end') not in (None,'') and not end) or
            (end and start and end<start)):
            return hold('合同日期冲突','合同起止日期不完整或倒置')
        estimated=end is None
        if estimated:
            end=_renewal_month(start,months)
            if not end:return hold('合同起止待核','缺少明确届满日，未同时取得履约起算日和有效固定月数')
            evidence=f'履约起算日 {start.isoformat()} 顺推 {months} 个自然月，仅供提前复核'
        else:
            evidence='合同明示届满日'
            if start and months is not None:
                ref=_renewal_month(start,months)
                if not ref or (ref-end).days not in (0,1):
                    return hold('合同期限冲突','明示届满日与固定期限不一致，核对分段履约、续签和变更条款')
        d=(end-day).days
        band=next((n for n in (90,60,30,7,0) if d>n),None)
        level='P0' if 0<=d<=7 and not estimated else 'P1' if d<=60 else 'P2'
        kind=('预计节点复核' if d<=0 else '预计续采跟踪') if estimated else (
            '届满后复核' if d<0 else '今日届满' if d==0 else '合同到期跟踪')
        action=('核续签、验收及新采购公告，不推定已终止' if d<=0 else
                '查续采意向、预算和服务衔接安排')
        if estimated:action='先查合同明示截止和补充协议，再'+action
        return mark(level,kind,evidence,action,end,band,('超过90天' if d>90 else
                    '已过节点' if d<0 else '当日' if d==0 else f'{next(n for n in (7,30,60,90) if d<=n)}天内'))
    if stage=='采购':
        end=_renewal_day(row.get('deadline'))
        if not end or end<_renewal_day(row['date']):
            return hold('投标截止待核','未核到有效的本次投标截止日')
        d=(end-day).days
        if d<0:return mark('P1','补查结果','原投标截止日已过','查结果、延期、终止和重招公告',end)
        return mark('P0' if d<=7 else 'P1','截止时刻待核' if not d else '投标截止提醒',
                    '采购公告列明的截止日，未判定具体时刻','先查截止时刻、资格、文件获取期限及更正公告',
                    end,7 if d>7 else 0 if d else None)
    if stage=='结果':
        return mark('P2','补查合同','已有成交结果，无法据此确定合同期限','查合同、起止日、验收和运维，排除在投')
    if stage=='意向':
        return mark('P2','跟踪意向','预算意向仍需正式公告核实','查正式采购公告与预算变更')
    return mark('P1','补查结果','单一来源公示未见可采信结果','按采购人、全称和项目号查成交结果与合同')


def _renewal_validate(row):
    check=_board_check
    check(isinstance(row,dict) and type(row.get('related')) is bool and type(row.get('hold',False)) is bool
          and row.get('stage') in tuple(_renewal_order) and _renewal_day(row.get('date')),
          '需明确采购阶段、关联状态和公告日期')
    for field in ('id','code','name','number','buyer','lot'):
        value=row.get(field)
        if value is None and field in ('number','buyer','lot'):continue
        check(isinstance(value,str) and value==value.strip() and len(value)<=512 and
              all(ch.isprintable() for ch in value) and (value or field in ('number','buyer','lot')),
              '采购预警来源标识或项目字段待核')
    check(re.fullmatch('[0-9]{6}',row['code']),'请核对预警地区代码')
    _pulse_private({k:row.get(k) for k in ('id','name','buyer','number','lot')})


def _renewal_key(row):
    # Missing identifiers are independent observations, never a fuzzy project match.
    key=[row['code'],row.get('buyer') or '',row.get('number') or '',row.get('lot') or '']
    if not key[1] or not key[2]:key.extend([row['name'],row['id']])
    return 'R'+_fp(key)[:24]


def _renewal_prior(prior,day):
    if prior is None:return {},{}
    _board_check(isinstance(prior,dict) and prior.get('schema')==_renewal_schema and
                 _renewal_day(prior.get('基准日')) and _renewal_day(prior['基准日'])<=day and
                 prior.get('状态摘要')==_fp({k:v for k,v in prior.items() if k!='状态摘要'}),
                 '上期预警摘要、格式或基准日待核')
    def bykey(key):
        rows=prior.get(key)
        _board_check(isinstance(rows,list) and all(isinstance(r,dict) and
                     isinstance(r.get('预警键'),str) and r.get('级别') in tuple(_renewal_levels)
                     and r.get('阶段') in tuple(_renewal_order) and _renewal_day(r.get('公告日'))
                     and isinstance(r.get('内容摘要'),str) and isinstance(r.get('保护标识'),list)
                     and all(isinstance(k,str) for k in r['保护标识']) for r in rows),'上期预警主键或归属异常')
        known={row['预警键']:row for row in rows}
        _board_check(len(known)==len(rows),'上期预警重复')
        return known
    current,unseen=bykey('预警'),bykey('累计未见')
    _board_check(not current.keys() & unseen.keys(),'上期预警与未见清单重复')
    return current,unseen


def _renewal_scan(rows,as_of,prior=None):
    """Read one complete, scope-checked observation set. Never mutate a prior snapshot."""
    day=_renewal_day(as_of)
    _board_check(day and isinstance(rows,list),'须提供公告明细与 YYYY-MM-DD 基准日')
    current,unseen=_renewal_prior(prior,day)
    sources={};groups={};lots={};after=0
    for row in rows:
        _renewal_validate(row)
        if _renewal_day(row['date'])>day:
            after+=1
            continue
        if row['id'] in sources:
            _board_check(sources[row['id']]==row,'同一公告标识内容冲突')
            continue
        sources[row['id']]=row
        key=_renewal_key(row)
        groups.setdefault(key,[]).append(row)
        if row.get('number') and row.get('buyer'):
            base=(row['code'],row['buyer'],row['number'])
            lots.setdefault(base,set()).add(row.get('lot') or '')
    alerts=[]
    for key,events in sorted(groups.items()):
        if not any(e['related'] for e in events):continue
        old=current.get(key) or unseen.get(key)
        ordered=sorted(events,key=lambda r:(_renewal_order[r['stage']],r['date'],r['id']))
        row=ordered[-1]
        siblings=lots.get((row['code'],row.get('buyer'),row.get('number')),set())
        reason=''
        if any(e.get('hold') or not e['related'] for e in events):
            reason='有待核、未确认匹配或关联冲突的来源'
        elif len(set(e['name'] for e in events))!=1:
            reason='同一采购人、项目号和包号对应多个项目名称'
        elif '' in siblings and len(siblings)>1:
            reason='同一项目有未指明包号和已分包的公告'
        elif not row.get('buyer') or (not row.get('number') and row['stage'] not in ('意向','公示','结果')):
            reason='缺少采购人或项目编号，禁止跨公告推定期限'
        elif len({e['stage'] for e in events})<len(events):
            reason='同阶段存在多个来源或版本，需逐一核实'
        elif [e['date'] for e in ordered]!=sorted(e['date'] for e in ordered):
            reason='公告阶段与时间次序不一致，核对轮次'
        ids=[e['id'] for e in ordered]
        guard=(old or {}).get('保护标识',[])
        # A partial later read must not revive a corrected, terminated or closed tender.
        if old and (old['项目名称']!=row['name'] or
                    (old['来源标识']==row['id'] and old['阶段']!=row['stage'])):
            reason='同号跨期项目名称或同址公告阶段发生变化'
        if (old and not reason and old['级别']!='待核' and row['date']>=old['公告日'] and
            _renewal_order[old['阶段']]<_renewal_order[row['stage']]):
            guard=[]
        lost=set(guard)-set(ids)
        if lost:reason='缺少上期用于判定的来源，先核实原件和本轮检索范围'
        protect=lost | {row['id']}
        if reason and not lost:protect.update(ids)
        fact=_renewal_follow(row,day,reason)
        fact.update(预警键=key,代码=row['code'],项目名称=row['name'],项目编号=row.get('number') or '',
                    采购人=row.get('buyer') or '',标包=row.get('lot') or '',来源标识=row['id'],
                    阶段=row['stage'],公告日=row['date'],依据标识=ids,保护标识=sorted(protect))
        signature=_fp({k:v for k,v in fact.items() if k not in ('剩余天数','下一提醒日')})
        change='恢复' if key in unseen else '新增' if not old else (
            '升级' if _renewal_levels[fact['级别']]<_renewal_levels[old['级别']] else
            '变更' if signature!=old['内容摘要'] else '持续')
        fact.update(变化=change,内容摘要=signature)
        alerts.append(fact)
    alerts.sort(key=lambda a:(_renewal_levels[a['级别']],a['日期'] or '9999-12-31',a['预警键']))
    keys={a['预警键'] for a in alerts}
    disappeared={k:v for k,v in current.items() if k not in keys}
    absent={k:v for k,v in {**unseen,**disappeared}.items() if k not in keys}
    todo=[a for a in alerts if a['变化']!='持续']
    counts={c+'数':sum(a['变化']==c for a in alerts) for c in ('新增','升级','变更','恢复','持续')}
    out=dict(schema=_renewal_schema,基准日=as_of,预警=alerts,本次提醒=todo,本轮未见=list(disappeared.values()),
             累计未见=list(absent.values()),未见数=len(disappeared),未来排除数=after,允许自动派单=False,
             允许自动验收=False,已外发=False,**counts)
    out['状态摘要']=_fp(out)
    return out


def _renewal_selftest():
    example=dict(code='999999',id='demo-renewal',buyer='演练采购单位',number='SIM-1',name='低空演练服务',
                 stage='合同',date='2026-01-01',lot=None,start='2026-01-31',months=1,related=True)
    first=_renewal_scan([example],'2026-02-21')
    repeat=_renewal_scan([example],'2026-02-22',first)
    missing=_renewal_scan([],'2026-02-23',repeat)
    back=_renewal_scan([example],'2026-02-24',missing)
    _board_check(first['预警'][0]['日期']=='2026-02-28' and not repeat['本次提醒'] and
                 missing['未见数']==back['恢复数']==1 and not back['已外发'],'合同预警演练不一致')
    return dict(状态='通过',虚构示例=True,月底参考日='2026-02-28',重复提醒数=0,恢复数=1,已外发=False)
