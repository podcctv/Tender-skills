# Procurement evidence and time-driven reminders. No external messages, actions or claims.
def _radar_parser(sub):
    t=sub.add_parser('transfer',help='本级入口优先，复用同组同层级的检索经验').add_subparsers(dest='action',required=True)
    t.add_parser('selftest')
    t.add_parser('demo').add_argument('--out',type=Path,required=True)
    p=t.add_parser('plan')
    for k in ('code','group'):p.add_argument('--'+k,required=True)
    p.add_argument('--as-of')
    p.add_argument('--feedback',action='append',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    t=sub.add_parser('radar',help='按已核对的采集快照复核采购和合同预警').add_subparsers(dest='action',required=True)
    t.add_parser('selftest')
    t.add_parser('demo').add_argument('--out',type=Path,required=True)
    p=t.add_parser('scan')
    p.add_argument('--store',type=Path,required=True)
    p.add_argument('--as-of',required=True)
    p.add_argument('--out',type=Path,required=True)


def _radar_combine(gov,previous,touched,track,scope,failed=()):
    # Preserve the first seen original per URL. A changed page cannot update dates implicitly.
    old=(previous or {}).get('原址',{})
    versions=(previous or {}).get('冲突',{}).copy()
    rows=dict(old)
    missing=set((previous or {}).get('未见',[]))
    if touched:
        missing=set(old)-set(gov)
        for rid,x in gov.items():
            if rid in old and x['sha256']!=old[rid]['sha256']:
                versions[rid]=x
            else:
                rows[rid]=x
                versions.pop(rid,None)
    group=_govproc_group(list(rows.values()))
    hold={rid for rid,_ in group['待核']}|missing|set(versions)
    # A replacement may name a different project. Unreadable pages can be corrections.
    unknown=sorted(set(failed)) if touched else (previous or {}).get('未解析',[])
    affected=list(versions.values())+[v for v in rows.values() if v['stage'] in ('更正','终止') and not v['number']]
    for rid,row in rows.items():
        if unknown or any(x['code']==row['code'] and x['buyer']==row['buyer'] and
             ((x['number'] and x['number']==row['number']) or x['name']==row['name']) and
             (not x['lot'] or not row['lot'] or x['lot']==row['lot']) for x in affected):
            hold.add(rid)
    for project in group['项目']:
        if hold.intersection(project['events']):
            project['status']='待核'
            hold.update(project['events'])
    unique={}
    for rid,row in sorted(rows.items()):
        prior=unique.get(row['sha256'])
        if not prior:unique[row['sha256']]=dict(row,hold=rid in hold)
        elif rid in hold:prior['hold']=True
    out=list(unique.values())
    # This template and Government Procurement have separate evidence paths.
    records=track['records']
    referenced=set()
    for item in track['历史关联']:
        referenced.update(item['candidates'])
        k=item['result'] if item['本轮已配对'] else item['notice']
        row=records[k]
        out.append(dict(row,code=scope['地区代码'],hold=not item['本轮已配对'] and
                        bool(item['candidates'] or '复核' in item['status'])))
    for rid,r in sorted(records.items()):
        if rid not in referenced and r['stage']=='结果' and r['related']:
            out.append(dict(r,code=scope['地区代码'],hold=True))
    group.update(未解析=unknown,未见=sorted(missing),原址=rows,冲突=versions,预警输入=out)
    _pulse_private(group)
    return group


def _radar_view(folder,events,alerts,sim):
    from html import escape
    def esc(v):return escape(str(v),quote=True)
    marks={'P0':'#a12b2b','P1':'#a4520b','P2':'#246177','待核':'#66577e'}
    body=[];items=alerts['预警']
    links={r['id']:r.get('url') for r in events}
    for a in items:
        refs=[]
        for rid in a['依据标识']:
            url=links.get(rid)
            if not sim and url and (_govproc_url(url) or re.fullmatch(r'https://(?:www\.)?sxcfjt\.net/notice/detail\.html\?id=[1-9]\d{0,9}',url)):
                refs.append('<a target="_blank" rel="noopener noreferrer" href="'+esc(url)+'">依据 '+str(len(refs)+1)+'</a>')
        due=a['日期'] or '日期待核'
        if a['剩余天数'] is not None:due+=' · '+('剩余 '+str(a['剩余天数'])+' 天' if a['剩余天数']>=0 else '已过 '+str(-a['剩余天数'])+' 天')
        level=esc(a['级别'])
        body.append('<article style="border-top:3px solid '+marks[a['级别']]+'"><b style="color:'+marks[a['级别']]+'">'+level+'　'+esc(a['类别'])+'</b><small>'+esc(a['变化'])+'</small><h2>'+esc(a['项目名称'])+'</h2><p>'+
                    esc(' · '.join(x for x in (a['代码'],a['采购人'],a['项目编号'],a['标包']) if x))+'</p><strong>'+esc(due)+'</strong><p>'+esc(a['依据'])+'</p><footer>'+esc(a['下一步'])+'</footer>'+'　'.join(refs)+'</article>')
    mark='虚构演练' if sim else '本地证据复核'
    counts=Counter(a['级别'] for a in items)
    status=''.join('<div>'+key+'<span>'+str(counts[key])+'</span></div>' for key in marks)
    html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>采购与合同预警 · """+mark+"""</title><style>
*{box-sizing:border-box}body{font:15px/1.65 'Microsoft YaHei',sans-serif;max-width:1000px;margin:auto;padding:22px;background:#f2f6f7;color:#163b40;overflow-wrap:anywhere}header{background:#113f43;color:white;border-radius:16px;padding:24px}h1,h2{margin:10px 0;line-height:1.4}h1{font-size:26px}h2{font-size:19px}nav{display:grid;grid-template-columns:repeat(4,1fr);margin-top:16px;color:#afe5d4}span{display:block;font-size:24px;color:white;font-weight:bold}article{padding:21px;border-radius:9px;background:white}p{color:#496268}small{float:right;background:#eef3f1;padding:2px 7px;border-radius:6px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(390px,100%),1fr));gap:14px}footer{background:#edf6f5;padding:10px;margin-bottom:12px}a{color:#006d65}
</style><header>"""+mark+'　/　'+esc(alerts['基准日'])+'<h1>采购与合同预警</h1>本期提醒 '+str(len(alerts['本次提醒']))+' 项　·　本轮未见 '+str(alerts['未见数'])+' 项<nav>'+status+'</nav></header><p>优先级用于安排核查。预计到期日须回看履约条款，投标前须复核公告原文、更正与截止时刻。提醒保存在本机。</p><main>'+(''.join(body) or '<article>暂无符合条件的线索，请核查覆盖范围。</article>')+'</main></html>'
    (folder/'采购与合同预警.html').write_text(html,encoding='utf-8',newline='')
    fields='级别 类别 代码 项目名称 项目编号 标包 采购人 日期 剩余天数 依据 下一步 变化 预警键'.split()
    with (folder/'待跟踪.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(fields)
        for a in items:
            vals=[str(a[k]) if a[k] is not None else '' for k in fields]
            w.writerow([("'"+v if v.lstrip().startswith(('=','+','-','@')) else v) for v in vals])


def _radar_generate(out,events,asof,sim,scope,source,seq):
    out=_pulse_path(out)
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    _board_check(_renewal_day(asof) and all(p.name in ('预警状态.json','.pulse.lock') or
        re.fullmatch(r'[0-9a-f]{64}',p.name) or p.name.startswith('.radar-') for p in out.iterdir()),'请选择独立的预警目录和有效日期')
    with _pulse_lock(out):
        last=_guard_path(out/'预警状态.json')
        before=None;identity=_fp([scope,source,asof,events])
        if last.exists():
            meta=read(last)
            key=meta['本期']
            _board_check(meta['归属']==scope and re.fullmatch('[0-9a-f]{64}',key) and seq>=meta['期数']
                and (seq!=meta['期数'] or source==meta['证据']) and meta['校验']==_fp({k:v for k,v in meta.items() if k!='校验'}),
                '非同一证据库、快照倒退或索引变化')
            old=_pulse_path(out/key)
            _board_check(_radar_hash(old)==meta['文件'],'预警文件变化，请核原件')
            before=read(_guard_path(old/'预警.json'))
        doc=_renewal_scan(events,asof,before)
        _pulse_private(doc)
        repeat=bool(before and identity==key)
        dest=_pulse_path(out/identity)
        if not repeat:
            with tempfile.TemporaryDirectory(prefix='.radar-',dir=out) as t:
                tmp=Path(t)
                d=tmp/'report';d.mkdir()
                write(d/'预警.json',doc)
                _radar_view(d,events,doc,sim)
                files=_radar_hash(d)
                m=dict(本期=identity,归属=scope,期数=seq,证据=source,文件=files)
                m['校验']=_fp(m)
                write(tmp/'new.json',m)
                if not dest.exists():d.rename(dest)
                _board_check(_radar_hash(dest)==files,'存在冲突快照，保留原件')
                os.replace(tmp/'new.json',last)
        items=doc['本次提醒'] if not repeat else []
        return dict(状态='复用' if repeat else '已生成',虚构示例=sim,基准日=asof,预警目录=str(dest),
                    线索数=len(doc['预警']),本次提醒数=len(items),本次提醒=items[:8],未见数=doc['未见数'],
                    级别统计=dict(Counter(x['级别'] for x in doc['预警'])),已外发=False,总表已更改=False)


def _radar_hash(folder):
    return {f:hashlib.sha256(_guard_path(folder/f).read_bytes()).hexdigest()
            for f in ['预警.json','采购与合同预警.html','待跟踪.csv']}


def _radar_demo(a):
    def check(out):
        sample=[_govproc_read(i['content'],i['url'],i['code'],True) for i in _govproc_samples()]
        return _radar_generate(out,sample,'2027-01-01',True,'demo',_fp(sample),1)
    if a.action=='demo':
        _board_check(not a.out.exists(),'演练需全新目录')
        return check(a.out)
    with tempfile.TemporaryDirectory() as t:
        first=check(Path(t));second=check(Path(t))
        _board_check(first['本次提醒数']>0 and second['本次提醒数']==0,'提醒重放有误')
        return dict(状态='通过',虚构示例=True,已联网=False,政府采购=_govproc_selftest(),合同=_renewal_selftest(),重复新增=0)
