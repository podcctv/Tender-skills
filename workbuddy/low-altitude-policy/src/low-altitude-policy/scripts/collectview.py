# Standalone local collection review. Only validated public notice URLs may become links.
def _collectview_cell(value):
    import unicodedata
    if value is None:return ''
    s=str(value)
    # Spreadsheets may ignore leading invisible characters or normalize fullwidth text.
    prefix=''.join(c for c in unicodedata.normalize('NFKC',s)
                   if not c.isspace() and not unicodedata.category(c).startswith('C'))
    return "'"+s if prefix.startswith(('=','+','-','@')) else s


def _collectview_csv(path,keys,rows):
    with path.open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(keys)
        for values in rows:writer.writerow([_collectview_cell(v) for v in values])


def _collectview_link(row,sim):
    u=row.get('url','')
    if sim:return ''
    return u if isinstance(u,str) and re.fullmatch(
        r'https://(?:www\.)?sxcfjt\.net/notice/detail\.html\?id=[1-9][0-9]{0,9}',u) else ''


def _collectview_report(root,summary,track):
    import base64
    from html import escape
    def esc(x):return escape(str(x),quote=True)
    def sha(s):return base64.b64encode(hashlib.sha256(s.encode('utf-8')).digest()).decode('ascii')
    def money(n):
        if n is None:return '未披露'
        from decimal import Decimal
        return format(Decimal(str(n)),',f')+' 元'
    sim=summary['虚构示例'] is not False
    run=summary['采购已计算'] is True
    mark='虚构演练' if sim else '公开来源'
    stamp=[mark,summary['地区代码'],summary['日期'],'计算' if run else '本轮未计算']
    meta='资料属性 地区代码 快照日 采购核对'.split()
    listing,learn=summary['列表核对'],summary['学习']
    records={**track['records'],**track['别名']}
    hidden=set(listing['未在当前列表出现'])
    def evidence(k):
        item=records[k]
        name=('公示' if item['stage']=='公示' else '结果')+' '+item['date']
        url=_collectview_link(item,sim)
        if url:name='<a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(name)+' ↗</a>'
        else:name=esc(name)
        if k in hidden:name+=' <small>列表未见</small>'
        return name
    # Only render public report fields, never embed the source records, raw URLs of failed
    # requests, or local paths in scripts. Public evidence links require an explicit click.
    _pulse_private([summary,track])
    new=set(track['新建议']) if run else set()
    recovered=set(track['恢复建议']) if run else set()
    queue=[];cards=[];projects=[];actions=[]
    for a in track['复核建议']:
        state=('沿用上期' if not run else '新增' if a['任务键'] in new else
               '恢复' if a['任务键'] in recovered else '继续')
        priority=a['优先级']
        links='　'.join(evidence(k) for k in a['关联'])
        actions.append(stamp+[state,priority,a['动作'],a['检索提示'],a['任务键'],' | '.join(a['关联'])])
        queue.append('<li><div><em class="'+('warn' if priority=='P0' else 'tag')+'">'+esc(priority)+
                     '</em> <b>'+esc(a['动作'])+'</b>　<small>'+esc(state)+'</small></div><p>'+
                     esc(a['检索提示'])+'</p><div class="links">'+links+'</div></li>')
    _collectview_csv(root/'复核建议.csv',meta+'状态 复核顺序 动作 检索提示 任务键 关联标识'.split(),actions)
    ranked=[]
    for p in track['历史关联']:
        status=('沿用上期' if not run else '本轮已配对' if p['本轮已配对'] else
                '待补结果' if not p['candidates'] and p['status']=='本轮未匹配结果' else '需复核')
        ranked.append((['需复核','待补结果','本轮已配对','沿用上期'].index(status),status,p))
    for _,status,p in sorted(ranked,key=lambda row:(row[0],row[2]['name'],row[2]['notice'])):
        notice,result=p['notice'],p['result']
        start,end=records[notice],records.get(result,{})
        note='上期采购数据，本轮未重新计算' if not run else p['status']
        links=evidence(notice)+('　'+evidence(result) if result else '')
        quote='下浮率 '+p['rate'] if p['rate'] else money(p['amount']) if result else '无已配对结果'
        projects.append(stamp+[status,note,p['name'],p['buyer'],p['number'],start['date'],p['budget'],
                     end.get('date'),p['amount'],p['rate'],p['supplier'],_collectview_link(start,sim),
                     _collectview_link(end,sim),notice,result])
        label='tag' if status in ('本轮已配对','沿用上期') else 'warn'
        cards.append(f'''<article data-status="{esc(status)}">
<div class="line"><em class="{label}">{esc(status)}</em><small>{esc(p['number'] or '编号待核')}</small></div>
<h3>{esc(p['name'])}</h3><p>{esc(p['buyer'])}</p>
<dl><div><dt>留存公示预算</dt><dd>{esc(money(p['budget']))}</dd></div>
<div><dt>历史成交披露</dt><dd>{esc(quote)}</dd></div>
<div><dt>历史成交单位</dt><dd>{esc(p['supplier'] or '待核')}</dd></div></dl>
<div class="line"><small>{esc(note)}</small><div class="links">{links}</div></div></article>''')
    _collectview_csv(root/'采购项目.csv',meta+'配对状态 说明 项目名称 采购人 历史编号 公示日 留存预算元 结果公告日 历史成交元 下浮率 历史成交单位 公示链接 结果链接 公示标识 结果标识'.split(),projects)
    list_note=(f"列表可见 {listing['已见详情数']} 个详情号。已留存 {listing['历史目标数']} 份低空公告，"
               f"其中 {len(hidden)} 份未出现在当前列表。" if listing['有可读列表'] else '本轮没有可供核对的列表，无法判断历史缺页。')
    extra='　'.join(evidence(k) for k in sorted(hidden) if k in records)
    def counts(data):return '　'.join(esc(k)+' '+esc(v) for k,v in sorted(data.items())) or '暂无'
    delta=track['差异']
    notice_note=(f"本轮已解析 {summary['已解析公告']} 份，其中 {summary['低空公告']} 份涉及低空。"
                 f"新增原址 {len(delta['新增'])}，变更待核 {len(delta['变更待核'])}，"
                 f"本轮未见 {len(delta['本轮未见'])}，重新见到 {len(delta['重新见到'])}。"
                 if run else '本轮没有重新计算采购配对。项目和复核事项仅供历史对照。')
    badges=[('响应 200 / 观察',str(summary['响应200'])+' / '+str(summary['观察数'])),
            ('历史项目',summary['历史项目']),('本轮配对',summary['本轮配对'] if run else '未计算'),
            ('新增复核建议',summary['新增建议'] if run else '—')]
    stats=''.join(f'<div><small>{esc(k)}</small><strong>{esc(v)}</strong></div>' for k,v in badges)
    title=('虚构演练 · ' if sim else '')+'低空采集复盘'
    subtitle='虚构样例，仅供离线回归。' if sim else '本地快照，链接仅在点击后访问。'
    learning=counts(learn.get('最近信号',{}))
    review=counts(learn.get('复核建议',{}))
    document=f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'sha256-{sha(_collectview_css)}'; script-src 'sha256-{sha(_collectview_js)}'">
<meta name="referrer" content="no-referrer"><title>{title}</title><style>{_collectview_css}</style></head>
<body><main><header><span>{mark}　／　区划 {esc(summary['地区代码'])}　／　{esc(summary['日期'])}</span>
<h1>{title}</h1><p>{subtitle}{esc(notice_note)}</p><div class="stats">{stats}</div></header>
<nav><a href="#queue">复核顺序</a><a href="#projects">采购对照</a><a href="#routes">入口学习</a></nav>
<aside><b>列表与详情交叉核对</b><p>{esc(list_note)}{esc(listing['建议'])}。列表不能证明全部查完。</p>
<div class="links">{extra}</div></aside>
<h2 id="queue">复核顺序 <small>共 {len(queue)} 项</small></h2>
<ol>{''.join(queue) or '<li>没有复核建议，仍须检查来源和完整性。</li>'}</ol>
<h2 id="projects">采购对照</h2>
<p>本轮配对按当前快照核算，可含复用的已存原件，不代表已重新访问网站。未见不等于撤回，配对不能证明可投标或资金已拨付。下浮率不折算成交价。</p>
<div class="controls"><input id="search" type="search" placeholder="项目、采购人、编号或成交单位" aria-label="搜索项目">
<select id="filter" aria-label="配对状态"><option value="">全部状态</option><option>需复核</option><option>待补结果</option>
<option>本轮已配对</option><option>沿用上期</option></select><button id="reset" type="button">重置</button>
<output id="count" aria-live="polite">{len(cards)} / {len(cards)}</output></div>
<div id="cards">{''.join(cards)}</div><p id="empty"{' hidden' if cards else ''}>当前没有符合条件的项目。</p>
<h2 id="routes">入口学习与访问限制</h2><div class="cols"><aside><b>反馈变化</b>
<p>新增 {esc(learn['新增反馈'])} 条，累计 {esc(learn['累计反馈'])} 条。排序分变化 {esc(learn['在册排序分有变化'])} 处，序位变化 {esc(learn['序位有变化'])} 处。</p>
<small>最近信号　{learning}</small></aside><aside><b>建议与限制</b><p>{review}</p>
<small>限流暂缓 {esc(learn['限流暂缓入口数'])} 个入口。原件待核 {len(summary['原件待核'])} 项。</small></aside></div>
<footer>排序变化仅用于复查。执行前核对团队停用、权限与限流条件。单次响应成功不证明原件、附件或效力已经核实。未自动派单、归档或验收。</footer>
</main><script>{_collectview_js}</script></body></html>'''
    with (root/'采集复盘.html').open('x',encoding='utf-8',newline='\n') as f:f.write(document)


_collectview_css='''
*{box-sizing:border-box}body{margin:0;background:#f3f6f5;color:#173238;font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1030px;margin:auto;padding:28px 26px 40px;overflow-wrap:anywhere}
header{padding:28px 32px;background:#123e43;color:white;border-radius:16px}
header span,header small,header p{color:#cce9e5}h1,h3,p,dd,ol{margin:0}h1{font-size:clamp(25px,4vw,35px);margin:6px 0}
h2{margin:26px 0 9px;font-size:21px}h3{margin:7px 0 3px;font-size:18px}
small,dt,footer,p{color:#476267}small,dt,footer,header span{font-size:13px}
.stats,dl,.cols{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.stats{margin-top:24px}
.stats div{border-left:2px solid #63beb1;padding-left:13px}.stats strong{display:block;font-size:25px;font-variant-numeric:tabular-nums}
nav,.controls,.line{display:flex;align-items:center;flex-wrap:wrap;gap:12px}.line{justify-content:space-between}
nav{padding:17px 0;gap:26px}a{color:#00695e;text-underline-offset:4px;font-weight:600}
a:hover{color:#863808}a:focus-visible,input:focus-visible,select:focus-visible,button:focus-visible{outline:3px solid #da8a47}
aside,article,ol{border:1px solid #d8e4e1;background:white;border-radius:13px;padding:18px 22px}
main>aside{background:#fffaf0;border-left:4px solid #cc8336}
ol{list-style:none;padding-block:4px;max-height:420px;overflow:auto}li{padding:13px 0}li+li{border-top:1px solid #e4edeb}
em{font-size:13px;font-style:normal;display:inline-block;border-radius:6px;padding:2px 9px}
.tag{color:#0d6058;background:#e2f3ef}.warn{background:#ffedd5;color:#853905}
.links{font-size:13px}.links a{display:inline-block}.controls{margin:16px 0}button,input,select{background:white;border-radius:8px;border:1px solid #b6c9c5;padding:8px 12px;font:inherit;color:inherit}
input{min-width:0;flex:1 1 260px}select,button{cursor:pointer}button:hover{background:#e1f1ec}
output{min-width:64px;text-align:right}article{margin-bottom:12px}dl{grid-template-columns:1fr 1fr 1.3fr;padding:14px 0;margin:15px 0;border-block:1px solid #e4edeb}
dd{font-size:16px;font-weight:600}.cols{grid-template-columns:1fr 1fr}footer{border-top:1px solid #d4dfdc;padding-top:16px;margin-top:22px}
@media(max-width:700px){main{padding:12px}header,article,aside,ol{padding:15px}.stats{grid-template-columns:1fr 1fr}.cols,dl{grid-template-columns:1fr}
dl>div{display:flex;flex-wrap:wrap;gap:10px;align-items:baseline}nav{gap:16px}.controls{gap:7px}}
@media print{ol{max-height:none;overflow:visible}article,li{break-inside:avoid}nav,.controls{display:none}header,header span,header p,header small{background:white;color:black}}
'''
_collectview_js='''
const get=id=>document.getElementById(id),q=get('search'),f=get('filter'),rows=Array.from(document.querySelectorAll('#cards article'));
function apply(){
 const keyword=q.value.trim().toLowerCase();let n=0;
 for(const item of rows){
   const show=(!f.value||f.value===item.dataset.status)&&item.textContent.toLowerCase().includes(keyword);
   item.hidden=!show;if(show)n++;
 }
 get('count').textContent=n+' / '+rows.length;get('empty').hidden=n>0;
}
q.addEventListener('input',apply);f.addEventListener('change',apply);
get('reset').addEventListener('click',()=>{q.value='';f.value='';apply();q.focus()});apply();
'''
