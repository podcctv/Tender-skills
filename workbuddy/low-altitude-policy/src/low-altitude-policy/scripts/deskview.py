# Standalone national drill-down, also bundled into batch.py.
def _deskview_projection(report):
    """Only expose fields used by the offline desk. No local paths, reviewer data or URL tokens."""
    import re
    from urllib.parse import urlsplit

    def text(v):
        return str(v) if type(v) in (str, int, float) else ''

    def columns(row, keys):
        return {key: text(row[key]) for key in keys.split() if key in row and text(row[key])}

    def source(v):
        try:
            url = urlsplit(text(v))
            host = url.hostname or ''
            if (url.scheme in ('http', 'https') and re.fullmatch(r'[A-Za-z0-9.-]+', host)
                    and url.username is None and '\\' not in url.netloc):
                return host + url.path
        except ValueError:
            pass
        return ''

    areas = [columns(r, '代码 名称 路径 上级 层级') for r in report.get('区域', [])]
    leads = []
    for r in report.get('商机', []):
        item = columns(r, '区划代码 区划路径 区划提示 线索号 项目键 项目号 项目名称 采购人 实施地区 年度 标包 '
                       '轮次 业务编号 标题 原文短摘 信号原文 阶段 状态 日期 截止日 采购方式 供应商 穿透状态 '
                       '金额元 金额性质 优先级 下一步 跟进日 建议渠道 检索锚点 核验日 末节点')
        for key in ('已核', '预算有据', '政策有据', '金额待核'):
            item[key] = r.get(key) is True
        for key in ('问题', '领域', '评级依据', '拦截原因', '售前建议', '补查项', '检索词', '并列待查节点'):
            values = r.get(key)
            item[key] = [s for s in values if type(s) is str and s] if type(values) is list else []
        item['项目成立'] = r.get('项目成立', True) is True
        score = r.get('评分')
        if type(score) is int and 0 <= score <= 100:
            item['评分'] = score
        detail = r.get('评分明细')
        item['评分明细'] = {k: v for k, v in detail.items()
                        if k in {'推进阶段', '近期核验', '需求线索', '预算依据', '政策依据', '窗口紧迫'}
                        and type(v) is int and 0 <= v <= 100} if type(detail) is dict else {}
        item['证据'] = []
        for node in r.get('证据', []):
            proof = columns(node, '节点号 类型 标题 业务编号 定位 原文短摘 日期 原件摘要 来源批次 核验日 发文地区 版本号 条款号 附件号 来源表 本地号 动作 标包 轮次')
            issues = node.get('问题')
            proof['问题'] = [v for v in issues if type(v) is str] if type(issues) is list else []
            proof.update(链接=source(node.get('链接')), 已核=node.get('已核') is True)
            item['证据'].append(proof)
        leads.append(item)
    return dict(虚构示例=report.get('虚构示例') is not False, 基准日=text(report.get('基准日')),
                底册年份=text(report.get('底册年份')), 区域=areas, 商机=leads)


def _deskview_html(report):
    """Build a portable snapshot. All display data passes through a field whitelist."""
    import base64
    import hashlib
    import json

    def digest(content):
        return base64.b64encode(hashlib.sha256(content.encode('utf-8')).digest()).decode('ascii')

    data = _deskview_projection(report)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    payload = payload.replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e')
    payload = payload.replace('\u2028', r'\u2028').replace('\u2029', r'\u2029')
    demo = '<strong id="demo">虚构演练 · 不作业务依据</strong>' if data['虚构示例'] else ''
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; script-src 'sha256-{digest(_deskview_js)}'; style-src 'sha256-{digest(_deskview_css)}'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{'虚构演练 · ' if demo else ''}全国低空商机全景工作台</title><style>{_deskview_css}</style></head>
<body>
<header><div class="frame flex">
<svg width="35" height="35" viewBox="0 0 36 36" aria-hidden="true"><rect width="36" height="36" rx="10" fill="#0c9387"/>
<path d="M6 20 29 7 20 30 16 20 6 20Z" fill="white"/><path d="M16 20 29 7 14 23Z" fill="#81efda"/><path d="m6 28 5-5m-1 7 4-4" fill="none" stroke="#81efda" stroke-width="1.6" stroke-linecap="round"/></svg>
<h1>低空商机全景工作台</h1>{demo}
<span id="date" class="push"></span>
</div></header>
<main class="frame">
<noscript>本页需在浏览器中启用 JavaScript 查看离线数据。</noscript>
<div class="flex trail">
<nav aria-label="地区路径" id="trail" class="flex"></nav>
<div class="switch flex push" id="scope" role="group" aria-label="地区范围">
<button id="all" aria-pressed="true">含下辖</button><button id="own" aria-pressed="false">仅本级</button>
</div></div>
<div class="workspace">
<aside class="card">
<div class="flex"><h2>区域分布</h2><span id="level" class="muted push"></span></div>
<input type="search" id="lookup" placeholder="搜地区名称或六位代码" aria-label="全国地区定位">
<p id="rankNote" class="muted"></p>
<div id="regions"></div>
<p id="areanote" class="muted"></p>
</aside>
<div class="content">
<div id="metrics"></div>
<section class="card">
<div class="flex panelhead"><h2>商机清单</h2><span id="count" role="status" class="muted"></span>
<button class="push outline" id="export"><svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M10 2v10m-4-4 4 4 4-4M3 12v5h14v-5"/></svg>导出筛选 CSV</button></div>
<div class="filters">
<input id="q" type="search" aria-label="全文检索" placeholder="搜项目、单位、证据…">
<select id="tier" aria-label="优先级"></select><select id="need" aria-label="需求"></select><select id="stage" aria-label="阶段"></select>
<button id="clear">重置筛选</button></div>
<div class="flex rowtools"><div id="legend" class="flex"></div><select id="sort" class="push" aria-label="排序"></select></div>
<div id="rows"></div>
<div id="pages" class="flex"></div>
</section></div>
</div>
<footer>本地快照 · 仅反映输入材料。商机评分用于安排核查顺序，投标前请另核原件、资格与截止时间。</footer>
</main>
<dialog aria-labelledby="subject"><div class="flex drawerbar"><b>商机详情</b><button class="push" id="close" aria-label="关闭详情">关闭 ×</button></div>
<div id="detail"></div></dialog>
<script id="report" type="application/json">{payload}</script><script>{_deskview_js}</script>
</body></html>"""


_deskview_css = r"""
:root{--ink:#152641;--green:#04766d;--muted:#5a687d;--line:#dfe5ed;--wash:#f0f4f8;--aqua:#e4f6f3;--blue:#415f9c}
[hidden]{display:none!important}.points{display:grid;grid-template-columns:minmax(0,1fr) 42px;gap:10px;align-items:center}
*{box-sizing:border-box}
body{margin:0;background:#f3f6fa;color:var(--ink);font:14px/1.55 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.frame{max-width:1510px;margin:auto;padding-inline:3.4%}
.flex{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.push{margin-left:auto}
h1,h2,h3,p,dl,dd,blockquote{margin:0}h1{font-size:20px;letter-spacing:.035em}h2{font-size:17px}h3{font-size:15px}
header{background:var(--ink);color:white}header .frame{padding-block:17px}#demo{color:#ffdf9b;font-size:12px;background:#413c3e;border:1px solid #66563e;border-radius:5px;padding:3px 8px}
#date{font-size:13px;color:#d2deeb}
.muted,footer,small,dt{font-size:12.5px;color:var(--muted)}
button,input,select{min-width:0;max-width:100%;font:inherit;color:inherit;border:1px solid #d6dee9;background:white;border-radius:7px;padding:8px 10px}
input::placeholder{color:#69778b}
button,select{cursor:pointer}
button:hover:not(:disabled),select:hover,input:hover{background:#f3f9fa;border-color:#66a6a4}
button:disabled{cursor:default;opacity:.55}
button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #18998b;outline-offset:2px}
.trail{padding-block:17px}#trail{gap:6px;color:#7d8b9f}#trail button{color:var(--muted);padding:4px 6px;font-weight:550;border:0;background:transparent}
#trail button:hover{color:var(--green);text-decoration:underline}#trail strong{font-size:17px;color:var(--ink)}
.switch{padding:3px;background:#e5ebf3;border-radius:8px;gap:3px}
.switch button{border:0;background:transparent;font-size:13px;padding:6px 15px;color:var(--muted)}
.switch [aria-pressed=true]{color:var(--ink);font-weight:650;background:white;box-shadow:0 1px 4px #15264112}
.workspace{display:grid;grid-template-columns:minmax(248px,22%) minmax(0,1fr);align-items:start;gap:18px}
.card,.metric{background:white;border:1px solid var(--line);border-radius:13px;box-shadow:0 2px 3px #15264103;min-width:0;padding:20px}
aside{position:sticky;top:12px;display:flex;flex-direction:column;max-height:calc(100vh - 24px)}
#lookup{margin-block:16px 11px;width:100%;font-size:13px}
#regions{overflow:auto;margin:9px -8px 0;scrollbar-width:thin;scrollbar-color:#cfdae6 white}
#areanote{padding-top:12px;margin-top:8px;border-top:1px solid var(--line)}
.region{display:block;text-align:left;width:100%;padding:9px 8px;border:0}
.region .flex{gap:6px}.region b{font-weight:550;flex:1}
.region em{font:inherit;font-weight:650;color:var(--green)}
.region[aria-pressed=true]{background:var(--aqua)}
.region progress{margin-top:6px;height:4px}
progress{display:block;width:100%;appearance:none;border:none;background:var(--wash);height:6px;color:var(--green);border-radius:7px;overflow:hidden}
progress::-webkit-progress-bar{background:var(--wash)}progress::-webkit-progress-value{background:var(--green);border-radius:7px}
progress::-moz-progress-bar{background:var(--green);border-radius:7px}
#metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:18px}
.metric{display:flex;flex-direction:column;justify-content:space-between;padding:16px 18px;line-height:1.4}
.metric b{font-size:32px;letter-spacing:-.02em;line-height:1.3;margin:6px 0}.metric b span{font-size:16px;font-weight:500;color:var(--muted);margin-left:5px}
.metric:first-child{background:linear-gradient(120deg,#172a49,#203b62);border-color:#213c62;color:white}
.metric:first-child small{color:#bed0e3}.metric:nth-child(2) b{color:var(--green)}
.metric span{font-weight:600;font-size:13px}
.panelhead{margin-bottom:16px}
.outline{color:var(--green);border-color:#b1d7d3;display:flex;align-items:center;gap:5px;font-weight:600;font-size:13px;padding:7px 12px}
.filters{display:grid;grid-template-columns:1.8fr 1fr 1.12fr 1fr auto;gap:8px}
.filters>*{width:100%;font-size:13px;padding:9px 8px}
.rowtools{margin:13px 0 12px}.rowtools select{font-size:13px;color:var(--muted);padding:5px}
#legend{gap:7px}
.badge,.chip{display:inline-block;color:var(--tone,#465972);background:var(--tint,#edf1f6);font-weight:650;border-radius:5px;font-size:12px;padding:3px 8px}
.chip{border-color:transparent}.chip[aria-pressed=true]{box-shadow:inset 0 0 0 1.5px currentColor}
.hot{--tone:#a53923;--tint:#ffede8}.track{--tone:#047269;--tint:#def5ef}.watch{--tone:#315b99;--tint:#e8effc}.hold{--tone:#915405;--tint:#fff2d9}
.listrow{width:100%;display:grid;grid-template-columns:minmax(160px,2.5fr) 1fr 1fr 1fr 14px;gap:12px;align-items:center;border:0;border-radius:0;border-bottom:1px solid #e6ebf1;padding:15px 12px;text-align:left}
.listrow>*{min-width:0}.listrow small,.listrow strong{display:block}.listrow small{margin-top:3px}
.listrow .arrow{font-size:20px;color:#7a8ca3}.listrow:hover .arrow{color:var(--green)}
.listhead{background:#f2f5f9;font-size:12px;color:var(--muted);border:0;padding-block:9px;border-radius:6px;font-weight:600}
.empty{margin-block:14px;padding:22px 10px;text-align:center;border:1px dashed var(--line);border-radius:9px;color:var(--muted);font-size:13px}
#pages:not(:empty){margin-top:18px;justify-content:center;font-size:13px}
#pages button{padding:5px 12px}
footer{padding:20px 0 32px;text-align:center}
dialog{width:min(600px,100%);max-width:100%;height:100%;max-height:100%;margin:0 0 0 auto;border:0;color:var(--ink);padding:0;box-shadow:-8px 0 60px #15264133}
dialog::backdrop{background:#0a1e3f66}body:has(dialog[open]){overflow:hidden}
.drawerbar{position:sticky;top:0;background:white;padding:14px 24px;border-bottom:1px solid var(--line)}
#close{font-size:13px;padding:5px 10px}
#detail{padding:22px 24px 45px}#subject{margin:12px 0 7px;font-size:20px}
#detail h3{margin:22px 0 10px}
dl{display:grid;grid-template-columns:78px minmax(0,1fr);gap:7px 10px;align-items:baseline}
dd{font-size:13px}.next{margin:16px 0;background:#ecf8f6;border-radius:8px;padding:14px}.next b{color:var(--green);display:block;margin-bottom:5px}
details{font-size:13px;border-top:1px solid var(--line);padding-block:10px}summary{cursor:pointer;font-weight:600;padding:3px 0}
details dl,blockquote{margin-top:9px}
blockquote{padding:10px;background:var(--wash);border-left:3px solid #9bb2ca;white-space:pre-wrap}
@media(max-width:1120px){
.frame{padding-inline:2%}.workspace{gap:12px;grid-template-columns:225px minmax(0,1fr)}
.card,.metric{padding:14px}#metrics{gap:8px;margin-bottom:12px}.metric b{font-size:28px}
.listrow{gap:8px;padding-inline:8px}
}
@media(max-width:920px){
.workspace{grid-template-columns:minmax(0,1fr)}aside{position:static;max-height:none}
#lookup{margin-block:8px}#regions{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));max-height:164px}
#areanote{margin-top:4px;padding-top:7px}
}
@media(max-width:680px){
.frame{padding-inline:12px}h1{font-size:18px}header .frame{padding-block:12px;gap:8px}
#date{font-size:12px}.trail{gap:7px;padding-block:10px}
#trail{gap:2px}#trail button{font-size:13px;padding-inline:2px}
.switch button{font-size:12px;padding:5px 10px}
#metrics,#regions{grid-template-columns:repeat(2,minmax(0,1fr))}
.metric{padding:11px}.metric b{margin:2px 0;font-size:24px}.metric small{font-size:11.5px}
#regions{max-height:121px}.region{padding:6px 8px;font-size:13px}
.filters{grid-template-columns:repeat(2,minmax(0,1fr))}.filters input{grid-column:1/-1}
.panelhead{gap:7px;margin-bottom:10px}.outline{padding:6px;font-size:12px}
.listhead{display:none}.listrow{grid-template-columns:1fr 1fr 1fr 12px;border-top:1px solid var(--line);border-bottom:0;padding-inline:0;font-size:13px}
.listrow>:first-child{grid-column:1/-1;font-size:14px}
.listrow small{font-size:12px}.badge,.chip{padding:3px 6px}
.drawerbar,#detail{padding-inline:16px}
}
"""


_deskview_js = r"""
'use strict';
const $ = id => document.getElementById(id);
const data = JSON.parse($('report').textContent);
const number = n => n.toLocaleString('zh-CN');
const el = (tag, cls='', text='') => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.textContent = text;
  return node;
};
const button = (title, handler, cls='') => {
  const node = el('button',cls,title);
  node.addEventListener('click',handler);
  return node;
};
const label = (s, cls='') => el('span',cls,s);
const flat = v => v == null ? '' : Array.isArray(v) ? v.map(flat).join('、') :
  typeof v === 'object' ? Object.values(v).map(flat).join(' ') : String(v);
const norm = v => flat(v).normalize('NFKC').toLowerCase();
const fields = (parent, obj, keys) => {
  const dl = el('dl');
  for (const key of keys.split(' ')) {
    const value = flat(obj[key]);
    if (value) dl.append(el('dt','',key),el('dd','',value));
  }
  if (dl.childElementCount) parent.append(dl);
};
function choice(id, all, opts) {
  $(id).add(new Option(all,''));
  for (const value of new Set(opts)) if (value) $(id).add(new Option(value,value));
}
function bar(value,max) {
  const n = el('progress');
  n.max = Math.max(max, 1);
  n.value = value;
  n.setAttribute('aria-hidden','true');
  return n;
}
function cell(value) {
  let s = flat(value).replaceAll('\0','');
  if (/^[\s\p{Cf}]*[=+@\-＝＋＠－]/u.test(s) || /^[\t\r\n]/.test(s)) s = "'" + s;
  return '"' + s.replaceAll('"','""') + '"';
}
function download(keys,rows) {
  const csv = [keys,...rows].map(line => line.map(cell).join(',')).join('\r\n');
  const file = new Blob(['\uFEFF',csv,'\r\n'],{type:'text/csv;charset=utf-8'});
  const url = URL.createObjectURL(file);
  const a = el('a');
  a.setAttribute('href',url);
  a.download = (data.虚构示例 ? '演练_' : '') + '商机筛选_' + data.基准日 + '.csv';
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url),3000);
}
const ROOT='000000', LOST='UNPLACED', tiers=['P0','P1','P2','待核','观察','存量','关闭'];
const area = new Map(data.区域.map(a => [a.代码,a]));
if (!area.has(ROOT)) area.set(ROOT,{代码:ROOT,名称:'国家',路径:'国家',层级:'国家级'});
const children = new Map(), path = new Map();
for (const a of area.values()) {
  let code = a.代码;
  const chain = [];
  while (area.has(code) && !chain.includes(code)) {
    chain.unshift(code);
    code = area.get(code).上级;
  }
  path.set(a.代码,chain);
  if (!children.has(a.上级)) children.set(a.上级,[]);
  children.get(a.上级).push(a.代码);
}
const rows = [...new Map(data.商机.map((r,i)=>[r.线索号 || i,r])).values()], size=12;
let selected=ROOT, local=false, page=1, filtered=[], totals=new Map();
const nameOf = code => code===ROOT ? '全国' : area.get(code).名称;
const titleOf = r => r.项目名称 || r.标题 || r.线索号 || '名称待核';
const count = code => totals.get(code) || 0;
const tierClass = t => ({P0:'hot',P1:'track',P2:'watch','待核':'hold'})[t] || '';
const badge = t => label(t || '待核','badge '+tierClass(t));
const scoreOf = r => ['P0','P1','P2'].includes(r.优先级) && Number.isInteger(r.评分) ? r.评分 : null;
function choose(code, exact=false) {
  selected=code;
  local=exact;
  $('lookup').value='';
  $('regions').scrollTop=0;
  render();
}
function showRegions() {
  const word = norm($('lookup').value.trim());
  const list = word ? [...area.keys()].filter(c=>norm([area.get(c).路径,c,nameOf(c)]).includes(word)) :
    [...(children.get(selected)||[])];
  list.sort((a,b)=>count(b)-count(a)||a.localeCompare(b));
  $('level').textContent=word ? '全国搜索' : area.get(selected).层级;
  $('rankNote').textContent = word ? '匹配 '+number(list.length)+' 个地区 · 含下辖' :
    list.length ? '按筛选后线索数排列 · 含下辖' : '已到所选地区末级';
  const max = Math.max(ownCount,...list.map(count));
  const pane=$('regions');
  pane.replaceChildren();
  function region(code,own) {
    const n=own ? ownCount : count(code);
    const link=button('',()=>choose(code,own),'region');
    const line=el('span','flex');
    const name=own ? (code===ROOT?'国家':nameOf(code))+'本级' : word && code!==ROOT ? area.get(code).路径 : nameOf(code);
    line.append(el('b','',name),el(n?'em':'small','',n?number(n):'无匹配'),label(own?'':'›','muted'));
    link.append(line,bar(n,max));
    if (own) link.setAttribute('aria-pressed', String(local));
    pane.append(link);
  }
  if (!word && selected!==LOST) region(selected,true);
  if (!word && selected===LOST) pane.append(el('p','empty','待核对项目实施地'));
  for (const code of list) region(code,false);
  if (word && !list.length) pane.append(el('p','empty','未匹配地区，请核对名称或代码'));
  $('areanote').textContent='区划底册 '+(data.底册年份 || '待核')+' · 无匹配只表示当前筛选未见线索。待定位单列。';
}
function metric(title,n,caption,denom) {
  const box=el('div','metric'), value=el('b','',number(n));
  if (denom!=null) value.append(label('/ '+number(denom)));
  box.append(label(title),value,el('small','',caption));
  return box;
}
function summary() {
  $('trail').replaceChildren();
  for (const c of path.get(selected)) {
    if (c!==ROOT) $('trail').append(label(' / '));
    $('trail').append(c===selected ? el('strong','',nameOf(c)) : button(nameOf(c),()=>choose(c)));
  }
  $('own').setAttribute('aria-pressed',String(local));
  $('all').setAttribute('aria-pressed',String(!local));
  $('scope').hidden=selected===LOST || !children.has(selected);
  const projects = new Set(filtered.filter(r=>r.项目成立).map(r=>r.项目键).filter(Boolean));
  const located = new Set(filtered.map(r=>r.区划代码).filter(c=>c!==LOST));
  const places = [...area.keys()].filter(c=>c!==LOST && (local?c===selected:path.get(c).includes(selected)));
  const bucket = key => filtered.filter(r=>r.优先级===key).length;
  const unplaced=selected===ROOT && !local ? count(LOST) : 0;
  const scopeNote=selected===LOST ? '请核实施地区' : !children.has(selected) ? '仅本级' :
    '本级 '+number(ownCount)+' · 含下辖 '+number(count(selected));
  $('metrics').replaceChildren(
    metric(local?'本级线索':'筛选线索',filtered.length,scopeNote),
    metric('优先跟进 P0',bucket('P0'),'P1 '+number(bucket('P1'))+' · P2 '+number(bucket('P2'))),
    metric('去重项目',projects.size,'同项目多标包计一次'),
    selected===LOST ? metric('待定位',filtered.length,'未纳入地区数') :
      metric('有线索地区',located.size,unplaced ? '另含待定位 '+number(unplaced)+' 条' : '含本级 · 非检索完成率',places.length));
  showRegions();
}
const dialog=document.querySelector('dialog');
function detail(row) {
  const d=$('detail'), tags=el('div','flex');
  tags.append(badge(row.优先级),label(row.阶段 || '阶段待核','badge'),label(row.状态,'muted'),label(row.已核?'本件已核':'本件待核','muted'));
  d.replaceChildren(tags);
  const h=el('h2','',titleOf(row));
  h.id='subject';
  d.append(h,el('p','muted',[row.实施地区,row.采购人,row.年度].filter(Boolean).join(' · ')));
  const next=el('div','next');
  next.append(el('b','',row.跟进日 ? '建议跟进 · '+row.跟进日 : '下一步'),label(row.下一步 || '复核材料'));
  for (const s of row.售前建议) next.append(el('p','',s));
  d.append(next);
  fields(d,row,'补查项 建议渠道 检索锚点 检索词');
  d.append(el('h3','','线索信息'));
  fields(d,row,'区划提示 领域 日期 核验日 截止日 采购方式 供应商 标包 轮次 业务编号 项目号 线索号');
  const score=scoreOf(row);
  d.append(el('h3','',score===null ? '暂不评分' : '优先级评分 · '+score+' / 100'));
  if (score!==null) {
    const dl=el('dl');
    for (const [key,val] of Object.entries(row.评分明细)) {
      const dd=el('dd','points');
      dd.append(bar(val,100),label(val+' 分'));
      dl.append(el('dt','',key),dd);
    }
    d.append(dl);
  }
  fields(d,row,'评级依据 拦截原因 问题');
  d.append(el('h3','','政策与资金'));
  const raw = row.金额元 || '';
  const value = raw.replace(/\d+(?=\.|$)/, s=>s.replace(/\B(?=(\d{3})+(?!\d))/g,','));
  const amount = (value ? value+' 元' : '未列金额')+(row.金额待核?' · 待核':'');
  fields(d,{...row,本笔金额:amount,政策依据:row.政策有据?'有据':'待核',预算依据:row.预算有据?'有据':'待核'},
    '穿透状态 政策依据 预算依据 本笔金额 金额性质');
  d.append(el('p','muted','金额仅对应本笔记录，不跨阶段相加。'));
  d.append(el('h3','','证据回溯 · '+number(row.证据.length)));
  fields(d,row,row.信号原文===row.原文短摘 ? '标题 原文短摘 并列待查节点' : '标题 信号原文 原文短摘 并列待查节点');
  if (!row.证据.length) d.append(el('p','empty','无关联证据，请回查原始材料'));
  for (const [i,node] of row.证据.entries()) {
    const proof=el('details');
    proof.open=row.末节点 ? node.节点号===row.末节点 : i===0;
    proof.append(el('summary','',[node.节点号===row.末节点?'本件':'',node.类型,node.标题 || node.节点号,node.已核?'已核':'待核'].filter(Boolean).join(' · ')));
    if (node.原文短摘) proof.append(el('blockquote','',node.原文短摘));
    fields(proof,node,'节点号 日期 核验日 业务编号 动作 标包 轮次 发文地区 来源批次 来源表 本地号 版本号 条款号 附件号 定位 链接 原件摘要 问题');
    d.append(proof);
  }
  dialog.showModal();
  dialog.scrollTop=0;
}
function listing() {
  const table=$('rows'), pages=$('pages');
  table.replaceChildren();
  pages.replaceChildren();
  $('count').textContent=number(filtered.length)+' 条';
  $('export').disabled=!filtered.length;
  if (!filtered.length) {
    table.append(el('p','empty','所选范围内没有匹配线索。可重置筛选或切换地区。'));
    return;
  }
  const head=el('div','listrow listhead');
  for (const field of ['项目 / 采购人','优先级','阶段 / 状态','跟进日','']) head.append(label(field));
  table.append(head);
  for (const r of filtered.slice((page-1)*size,page*size)) {
    const entry=button('',()=>detail(r),'listrow');
    const project=label(''), priority=label(''), stage=label(''), date=label('');
    const score=scoreOf(r);
    const place=r.区划代码===LOST?'待定位':r.区划路径 || r.实施地区;
    project.append(el('strong','',titleOf(r)),el('small','',[place,r.采购人].filter(Boolean).join(' · ')));
    const extras=[r.标包, r.轮次 ? '轮次 '+r.轮次 : '',...r.领域].filter(Boolean);
    if (extras.length) project.append(el('small','',extras.join(' · ')));
    priority.append(badge(r.优先级),el('small','',score===null?'未评分':score+' 分'));
    stage.append(label(r.阶段 || '待核'),el('small','',r.状态));
    date.append(label(r.跟进日 || '—'));
    if (r.截止日) date.append(el('small','','截止 '+r.截止日));
    entry.append(project,priority,stage,date,label('›','arrow'));
    table.append(entry);
  }
  const n=Math.ceil(filtered.length/size);
  if (n>1) {
    function turn(delta) {
      page+=delta;
      listing();
      table.scrollIntoView({block:'start'});
    }
    const prev=button('上一页',()=>turn(-1)), after=button('下一页',()=>turn(1));
    prev.disabled=page===1;
    after.disabled=page===n;
    pages.append(prev,label(page+' / '+n,'muted'),after);
  }
}
let ownCount=0;
const searchable=new Map();
const rank = r=>tiers.indexOf(r.优先级);
const compare = (a,b) => rank(a)-rank(b) || (scoreOf(b)||0)-(scoreOf(a)||0) ||
  (a.跟进日 || '9999').localeCompare(b.跟进日 || '9999') || (a.截止日 || '9999').localeCompare(b.截止日 || '9999');
function render() {
  page=1;
  const keywords=norm($('q').value.trim()).split(/\s+/).filter(Boolean);
  const focus=$('tier').value, domain=$('need').value, stage=$('stage').value, sort=$('sort').value;
  const counts=new Map();
  totals=new Map();
  filtered=[];
  ownCount=0;
  for (const r of rows) {
    if (domain && !r.领域.includes(domain) || stage && r.阶段!==stage) continue;
    if (keywords.length) {
      if (!searchable.has(r)) searchable.set(r,norm(r));
      if (!keywords.every(w=>searchable.get(r).includes(w))) continue;
    }
    const chain=path.get(r.区划代码) || [];
    const own=r.区划代码===selected;
    const here=local ? own : chain.includes(selected);
    if (here) counts.set(r.优先级,(counts.get(r.优先级)||0)+1);
    if (focus && r.优先级!==focus) continue;
    for (const c of chain) totals.set(c,count(c)+1);
    if (own) ownCount++;
    if (here) filtered.push(r);
  }
  filtered.sort((a,b)=>{
    if (sort==='跟进日最近') return (a.跟进日||'9999').localeCompare(b.跟进日||'9999')||compare(a,b);
    if (sort==='截止日最早') return (a.截止日||'9999').localeCompare(b.截止日||'9999')||compare(a,b);
    if (sort==='最新记录') return (b.日期||'').localeCompare(a.日期||'')||compare(a,b);
    return compare(a,b);
  });
  $('legend').replaceChildren();
  for (const t of tiers) {
    if (!counts.has(t) && t!==focus) continue;
    const chip=button(t+' · '+number(counts.get(t)||0),()=>{
      $('tier').value=t===focus?'':t;
      render();
    },'chip '+tierClass(t));
    chip.setAttribute('aria-pressed',String(t===focus));
    $('legend').append(chip);
  }
  summary();
  listing();
}
$('date').textContent='离线快照  /  '+(data.基准日 || '日期待核');
choice('tier','全部优先级',tiers);
choice('need','全部需求',rows.flatMap(r=>r.领域).sort());
choice('stage','全部阶段',rows.map(r=>r.阶段));
choice('sort','优先级排序',['跟进日最近','截止日最早','最新记录']);
for (const key of ['tier','need','stage','sort']) $(key).addEventListener('change',render);
$('q').addEventListener('input',render);
$('lookup').addEventListener('input',()=>{showRegions();$('regions').scrollTop=0;});
$('own').addEventListener('click',()=>choose(selected,true));
$('all').addEventListener('click',()=>choose(selected));
$('close').addEventListener('click',()=>dialog.close());
dialog.addEventListener('click',e=>{if (e.clientX<dialog.getBoundingClientRect().left) dialog.close();});
$('clear').addEventListener('click',()=>{
  for (const key of ['q','tier','need','stage','sort','lookup']) $(key).value='';
  render();
});
$('export').addEventListener('click',()=>{
  const keys='虚构示例 基准日 区划代码 区划路径 区划提示 线索号 项目号 项目名称 采购人 标包 轮次 业务编号 标题 阶段 状态 日期 截止日 领域 优先级 评分 评级依据 拦截原因 问题 跟进日 下一步 证据号'.split(' ');
  download(keys,filtered.map(r=>{
    const item={...r,虚构示例:data.虚构示例?'是':'否',基准日:data.基准日,评分:scoreOf(r),证据号:r.证据.map(n=>n.节点号)};
    return keys.map(k=>item[k]);
  }));
});
render();
"""
