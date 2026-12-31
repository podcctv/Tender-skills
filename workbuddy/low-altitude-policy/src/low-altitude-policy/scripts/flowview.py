# Offline viewer. The release embeds this module in batch.py.
def _flowview_projection(report):
    """Pass only display data to the viewer. Preserve string identifiers verbatim."""
    import re
    from urllib.parse import urlsplit

    def text(x):
        return str(x) if type(x) in (str, int, float) else ''

    def source(value):
        # Never create a link, load the document, or export signed query parameters.
        try:
            url = urlsplit(text(value))
            host = url.hostname or ''
            if (url.scheme in ('http', 'https') and re.fullmatch(r'[A-Za-z0-9.-]+', host)
                    and url.username is None and '\\' not in url.netloc):
                return host + url.path
        except ValueError:
            pass
        return ''

    def rows(data, fields):
        result = []
        for row in data:
            item = {}
            for key in fields.split():
                value = row.get(key)
                if key == '已核':
                    item[key] = value is True
                elif key == '链接':
                    item[key] = source(value)
                elif key in ('问题', '节点号', '已核节点号') and isinstance(value, list):
                    item[key] = [text(s) for s in value if text(s)]
                elif text(value):
                    item[key] = text(value)
            result.append(item)
        return result

    common = '项目号 项目名称 采购人 实施地区 节点号 '
    money = report.get('金额') or {}
    return {
        '虚构示例': report.get('虚构示例') is not False,
        '基准日': text(report.get('基准日')),
        '项目': rows(report.get('项目', []), common + '年度 已核节点号 穿透状态 下一步'),
        '节点': rows(report.get('节点', []), common + '类型 已核 发文地区 发文层级 标题 年度 标包 轮次 日期 '
                   '业务编号 动作 金额 单位 金额性质 币种 截止日 供应商 原件摘要 定位 链接 原文短摘 问题 '
                   '来源批次 来源表 本地号 版本号 条款号 原阶段 采购方式'),
        '关联': rows(report.get('关联', []), '关联号 上游 下游 关系 已核 定位 问题 原文短摘 提出依据 跨号依据'),
        '缺口': rows(report.get('缺口', []), '缺口号 对象 问题 下一步'),
        '标包': rows(report.get('标包', []), common + '年度 标包 轮次 业务编号 类型 日期 截止日 采购方式 供应商 状态 下一步 复核原因'),
        '汇总': rows(money.get('汇总', []), common + '年度 轮次 阶段 金额性质 金额元 取值范围 状态'),
        '明细': rows(money.get('明细', []), common + '年度 轮次 标包 类型 业务编号 金额 单位 币种 金额性质 金额元 处理 说明'),
        '提示': rows(money.get('提示', []), '代码 项目号 节点号 说明')
    }


def _flowview_html(report):
    """Render a complete offline evidence browser without remote or local dependencies."""
    import base64
    import hashlib
    import json

    def digest(content):
        return base64.b64encode(hashlib.sha256(content.encode('utf-8')).digest()).decode('ascii')

    data = _flowview_projection(report)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    payload = payload.replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e')
    payload = payload.replace('\u2028', r'\u2028').replace('\u2029', r'\u2029')
    label = '<strong id="demo">虚构演练 · 不可用于业务判断</strong>' if data['虚构示例'] else ''
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; script-src 'sha256-{digest(_flowview_js)}'; style-src 'sha256-{digest(_flowview_css)}'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{'虚构演练 · ' if label else ''}低空经济政策与资金穿透分析</title>
<style>{_flowview_css}</style></head>
<body><header><div class="wrap bar"><h1>政策与资金穿透分析</h1>{label}<span id="stamp"></span></div></header>
<main class="wrap">
<noscript>请在浏览器中打开此文件并启用 JavaScript 查看离线数据。</noscript>
<section class="panel hero">
<div class="bar"><label for="project">项目范围</label><select id="project"></select><span id="state"></span></div>
<div id="summary"></div>
</section>
<nav id="tabs" aria-label="分析视图"></nav>
<div id="body"></div>
<footer>离线只读 · 仅展示本次输入的资料。点击证据编号可在本页查看原文短摘、定位和摘要。请对照原件复核。</footer>
</main>
<script id="report" type="application/json">{payload}</script>
<script>{_flowview_js}</script></body></html>'''


_flowview_css = r"""
*{box-sizing:border-box}body{margin:0;background:#f1f5f7;color:#162f43;font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
header{background:#112e42;color:white}.wrap{max-width:1400px;padding:0 3%;margin:auto}.bar{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
header .bar{padding-block:18px}h1,h2,h3,p{margin:0}h1{font-size:21px;letter-spacing:.05em}h2{font-size:18px}h3{font-size:15px}
#demo{color:#543200;background:#ffd993;border-radius:5px;padding:3px 9px}#stamp{margin-left:auto;color:#cae2ed;font-size:13px}
.panel{background:white;border:1px solid #d9e3e8;border-radius:13px;min-width:0;padding:18px}
.hero{margin-top:20px;padding:17px 20px}label,#state{font-weight:650}#project{flex:1;min-width:180px;max-width:100%;font-weight:600}
#summary{margin-top:12px;display:flex;gap:5px 25px;flex-wrap:wrap;align-items:baseline}#state,.accent{color:#006954}
button,input,select{max-width:100%;border:1px solid #cbd7df;padding:8px 12px;border-radius:7px;background:white;font:inherit;color:inherit}
button,select{cursor:pointer}button:hover{background:#edf6f6;border-color:#679a9d}button:disabled{opacity:.5;cursor:default}
:focus-visible{outline:3px solid #208699;outline-offset:2px}nav{display:flex;gap:8px;margin:15px 0;flex-wrap:wrap}
nav button{border:0;background:transparent;font-weight:bold}nav [aria-pressed=true]{background:#133f53;color:white}
.muted,small,footer{color:#536977}.muted,small{font-size:13px}footer{padding:22px 0 32px;font-size:13px}
.split{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:16px;align-items:start}
.filters{gap:8px;margin:0 0 12px}.filters input{flex:1;min-width:150px;width:100%}.filters>*{padding:7px 10px}
.stages{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:5px;margin:12px 0}.stages button{padding:7px 1px;border-top:3px solid var(--tone);background:var(--tint);font-size:13px;line-height:1.4}
.stages b{font-size:17px;display:block;color:var(--tone)}.stages [aria-pressed=true]{box-shadow:inset 0 0 0 2px var(--tone)}
.t0{--tone:#335ca7;--tint:#edf3ff}.t1{--tone:#207052;--tint:#e7f7ef}.t2{--tone:#016977;--tint:#e4f5f7}
.t3{--tone:#924c16;--tint:#fff2de}.t4{--tone:#a33931;--tint:#fff0eb}.t5{--tone:#66409a;--tint:#f3efff}.t6{--tone:#35546d;--tint:#edf2f7}.t7{--tone:#674629;--tint:#f3ede7}
.tag,.flag{display:inline-block;font-weight:650;font-size:12px;border-radius:4px;padding:2px 7px}
.tag{background:var(--tint);color:var(--tone)}.flag{background:#eaf4f2;color:#086052}.warn{background:#fff1d7;color:#884511}
.entry{display:block;text-align:left;width:100%;padding:12px;margin-top:9px;border-color:#dfe7eb}.entry b{display:block;margin:5px 0}
.entry[aria-pressed=true]{background:#f0faf8;border-color:#087968;box-shadow:inset 3px 0 #087968}
.entry .bar,.detail .bar{gap:7px}.end{margin-left:auto}.amount{font-weight:bold;font-size:15px;color:#113b54}
.detail{position:sticky;top:12px;max-height:calc(100vh - 24px);overflow:auto;scroll-margin-top:10px}
.detail h2{margin:10px 0}.detail h3{margin:17px 0 6px}.detail p,.notice{margin-block:8px}
blockquote{white-space:pre-wrap;margin:8px 0;background:#f1f6f9;border-left:3px solid #5a8194;padding:10px 13px}
dl{display:grid;grid-template-columns:75px minmax(0,1fr);margin:8px 0;gap:5px 8px}
dt{color:#526878}dd{margin:0}code{font-size:12px}.edge{border-top:1px solid #e1e9ed;padding:10px 0}
.jump{font-size:13px;color:#045e70;font-weight:600;text-align:left;padding:4px 8px;background:#edf7f9;border:1px solid #d0e4e8;margin:2px}
.pages{margin-top:11px;justify-content:center}.pages button{padding:5px 12px}.back{display:none}
.table{overflow:auto;margin-top:12px;max-height:67vh}table{border-collapse:collapse;min-width:100%;text-align:left;font-size:13px}
th,td{padding:10px;min-width:92px;border-bottom:1px solid #e3ebef;max-width:340px;vertical-align:top}
th{position:sticky;top:0;background:#edf3f6;white-space:nowrap}td.wide{min-width:195px}tr:nth-child(even){background:#f9fbfc}
tr:hover{background:#f0f8f8}.wide:first-child{min-width:245px}.section{margin-bottom:14px}.empty{padding:20px 0;text-align:center;color:#526878}
@media(max-width:870px){
.split{grid-template-columns:1fr}.detail{position:static;max-height:none}.back{display:block}
.wrap{padding-inline:12px}.panel{padding:13px}#stamp{margin-left:0}#project{flex-basis:100%}h1{font-size:19px}
.bar,nav{gap:6px}.stages{gap:3px}.stages button{font-size:12px}.stages b{font-size:15px}nav button{flex:1;padding:8px 3px;font-size:13px}
.filters input{flex-basis:100%}.filters select{flex:1}.hero{margin-top:12px}.filters button{font-size:13px}
}
"""


_flowview_js = r"""
'use strict';
const $ = id => document.getElementById(id);
const db = JSON.parse($('report').textContent);
const stages = ['政策','资金','预算','意向','招标','结果','合同'];
if(db.节点.some(n=>n.类型==='待分类')) stages.push('待分类');
const names = ['政策','资金','预算','意向','招标','结果','合同','其他'];
function rank(n){
  if(n.类型==='政策'){
    const level=['国家','省','市','县','区'].findIndex(x=>n.发文层级?.startsWith(x));
    return level<0?6:level;
  }
  const i=stages.indexOf(n.类型);
  return i<0?99:10+i;
}
const nodes = new Map(db.节点.map(n => [n.节点号,n]));
const links = new Map(db.关联.map(r => [r.关联号,r]));
const join = (...values) => values.filter(Boolean).join(' · ');
const ids = v => Array.isArray(v) ? v : String(v || '').split('|').map(x=>x.trim()).filter(Boolean);
const show = v => Array.isArray(v) ? v.join('；') : v || '';
function el(tag, cls='', text='') {
  const t = document.createElement(tag);
  if(cls) t.className = cls;
  if(text) t.textContent = text;
  return t;
}
function button(title, action, cls='') {
  const t = el('button',cls,title);
  t.addEventListener('click',action);
  return t;
}
function option(parent, title, value) {
  const t = el('option','',title);
  t.value = value;
  parent.append(t);
}
function flag(ok,yes='已核',no='待核') {
  return el('span',ok?'flag':'flag warn',ok?yes:no);
}
function badge(n) {
  const i = stages.indexOf(n.类型);
  return el('span','tag t'+(i<0?6:i),n.类型||'其他');
}
function pairs(fields) {
  const d = el('dl');
  for(const [k,v] of fields) if(v) {
    const dd = el('dd');
    dd.append(k==='原件摘要' ? el('code','',v) : v);
    d.append(el('dt','',k),dd);
  }
  return d;
}
const buttons = [];
let current, scope, checked, visible, related, tab=0;
let search='', kind='', review='', focusID='', page=0;
const pageSize=10;
function reset() {
  search=''; kind=''; review=''; focusID=''; page=0;
}
function selectProject() {
  const ix = Number($('project').value);
  current = db.项目[ix];
  scope = current ? new Set(ids(current.节点号)) : new Set(nodes.keys());
  checked = new Set(current ? ids(current.已核节点号) : []);
  visible = db.节点.filter(n=>scope.has(n.节点号)).sort((a,b)=>rank(a)-rank(b)||
    (a.日期||'').localeCompare(b.日期||''));
  const belongs = r => {
    const members=ids(r.节点号);
    return !current || (members.length && members.every(x=>scope.has(x)));
  };
  related = {};
  for(const name of ['标包','明细','汇总','提示']) related[name]=db[name].filter(belongs);
  related.缺口 = db.缺口.filter(g=>{
    const r=links.get(g.对象);
    return !current || scope.has(g.对象) || (r && scope.has(r.上游) && scope.has(r.下游));
  });
  $('state').textContent = current ? current.穿透状态 || '状态待核' : db.项目.length+' 个项目';
  $('summary').replaceChildren(
    el('b','',current ? current.下一步 || '请核对关联证据' : '全库范围含未归入项目的资料'),
    el('span','muted',join(visible.length+' 条证据',current?visible.filter(n=>n.已核&&checked.has(n.节点号)).length+' 条在已核链上':'',
      related.标包.length+' 条采购状态',related.缺口.length+' 项缺口'))
  );
  reset(); view(tab);
}
function view(which) {
  tab=which;
  buttons.forEach((b,i)=>b.setAttribute('aria-pressed',String(i===tab)));
  const body=$('body');
  body.replaceChildren();
  if(!tab){ chain(body); return; }
  if(tab===1) {
    table(body,'分口径金额','跨阶段、年度、轮次和项目不可相加。仅按对应的金额性质和取值范围查阅。',
      related.汇总,'项目 年度 轮次 阶段 金额性质 金额元 取值范围 状态 节点号');
    table(body,'金额核查提示','',related.提示,'代码 项目号 节点号 说明');
    table(body,'原始金额与处理依据','按原文单位保留。未计入的金额不作零元处理。',related.明细,
      '项目 年度 轮次 标包 类型 业务编号 金额性质 金额 单位 币种 金额元 处理 说明 节点号');
  } else if(tab===2) {
    table(body,'采购进展','按标包和轮次跟踪。窗口、截止时间与供应商信息请按最新公告复核。',related.标包,
      '项目 标包 轮次 状态 下一步 复核原因 截止日 节点号 业务编号 年度 类型 日期 采购方式 供应商');
  } else {
    table(body,'补证清单',current?'此处仅列项目内的证据和关联。全局及跨项目缺口请切换到全部项目。':'含全局及尚未归入项目的缺口。',
      related.缺口,'缺口号 对象 问题 下一步');
  }
}
function point(id) {
  reset(); focusID=id;
  page=Math.floor(visible.findIndex(n=>n.节点号===id)/pageSize);
  view(0); reveal();
}
function jump(id,label=id) {
  if(!scope.has(id) || !nodes.has(id)) return el('span','',label);
  return button(label,()=>point(id),'jump');
}
function table(body,title,hint,records,columns) {
  const panel=el('section','panel section');
  body.append(panel);
  panel.append(el('h2','',title+' · '+records.length));
  if(hint) panel.append(el('p','muted notice',hint));
  if(!records.length){panel.append(el('p','empty','当前范围暂无记录'));return;}
  const wrap=el('div','table'), t=el('table'), head=t.createTHead().insertRow(), rows=t.createTBody();
  const fields=columns.split(' ');
  for(const k of fields) head.append(el('th','',k==='金额元'?'折合金额（元）':k));
  function addRow(row) {
    const tr=rows.insertRow();
    for(const k of fields) {
      const cell=tr.insertCell();
      if(['项目','说明','下一步','问题','复核原因','取值范围','供应商'].includes(k)) cell.className='wide';
      if(k==='项目') {
        cell.append(el('b','',row.项目名称 || row.项目号 || '—'),
          el('div','muted',join(row.项目号,row.采购人,row.实施地区)));
      } else if(k==='节点号' && row[k]) {
        for(const id of ids(row[k])) cell.append(jump(id));
      } else if(k==='对象' && nodes.has(row[k])) {
        cell.append(jump(row[k]));
      } else if(k==='对象' && links.has(row[k])) {
        const r=links.get(row[k]);
        cell.append(el('div','muted',join(row[k],r.关系)),jump(r.上游),' → ',jump(r.下游));
      } else {
        cell.textContent=show(row[k]) || '—';
      }
    }
  }
  // Bound DOM size for multi-region batches. Each table has its own scope and page.
  const limit=50;
  if(records.length>10) {
    const tools=el('div','bar filters'), q=el('input'), status=el('small');
    q.type='search'; q.placeholder='搜索本表'; q.setAttribute('aria-label','搜索'+title);
    let index=0, filtered=records;
    const prev=button('上一页',()=>{index--;paint();}), next=button('下一页',()=>{index++;paint();});
    function paint(){
      const start=index*limit, end=Math.min(start+limit,filtered.length);
      rows.replaceChildren(); filtered.slice(start,end).forEach(addRow);
      prev.disabled=index===0; next.disabled=end===filtered.length;
      status.textContent=filtered.length?(start+1)+'–'+end+' / '+filtered.length:'无匹配记录';
      wrap.scrollTop=0;
    }
    q.addEventListener('input',()=>{
      const term=q.value.trim().toLowerCase();
      filtered=term?records.filter(r=>Object.values(r).join(' ').toLowerCase().includes(term)):records;
      index=0; paint();
    });
    tools.append(q,status);
    if(records.length>limit) tools.append(prev,next);
    panel.append(tools); paint();
  } else records.forEach(addRow);
  wrap.append(t); panel.append(wrap);
}
function reveal() {
  const detail=$('detail');
  detail.scrollTop=0;
  detail.focus({preventScroll:true});
  if(window.matchMedia('(max-width:870px)').matches) detail.scrollIntoView();
  else if(detail.getBoundingClientRect().top>innerHeight*.5) $('body').scrollIntoView();
}
function chain(body) {
  const box=el('div','split'), left=el('section','panel'), right=el('aside','panel detail');
  left.id='list'; right.id='detail'; right.tabIndex=-1;
  body.append(box); box.append(left,right);
  const controls=el('div','bar filters'), q=el('input'), selector=el('select');
  q.type='search'; q.placeholder='搜标题、业务编号、采购人或供应商'; q.value=search;
  q.setAttribute('aria-label','搜索当前范围内的证据');
  selector.setAttribute('aria-label','证据核验状态');
  option(selector,'全部状态',''); option(selector,'已核证据','ok'); option(selector,'待核证据','hold');
  if(current) option(selector,'已核链上','chain');
  selector.value=review;
  q.addEventListener('input',()=>{search=q.value;page=0;paint();});
  selector.addEventListener('change',()=>{review=selector.value;page=0;paint();});
  controls.append(q,selector,button('重置',()=>{reset();view(0);}));
  const bar=el('div','stages'), count=el('p','muted'), list=el('div'), pages=el('div','bar pages');
  left.append(controls,bar,count,list,pages);
  function paint(){
    const term=search.toLowerCase().trim();
    const matches=visible.filter(n=>
      (!term || Object.values(n).join(' ').toLowerCase().includes(term)) &&
      (!review || (review==='chain'?checked.has(n.节点号)&&n.已核:(review==='ok')===n.已核)));
    bar.replaceChildren();
    stages.forEach((s,i)=>{
      const b=button('',()=>{kind=kind===s?'':s;page=0;paint();},'t'+i);
      b.setAttribute('aria-pressed',String(kind===s));
      b.append(el('b','',String(matches.filter(n=>n.类型===s).length)),names[i]);
      bar.append(b);
    });
    const hits=matches.filter(n=>!kind||n.类型===kind);
    const slice=hits.slice(page*pageSize,(page+1)*pageSize);
    if(!slice.some(n=>n.节点号===focusID)) focusID=slice[0]?.节点号;
    count.textContent=hits.length+' 条证据 · 点击阶段筛选，按关联记录核对上下游。';
    list.replaceChildren(); pages.replaceChildren();
    if(!hits.length) list.append(el('p','empty','未找到匹配证据，请调整项目或筛选条件。'));
    for(const n of slice) {
      const b=button('',()=>{focusID=n.节点号;paint();reveal();},'entry');
      const top=el('div','bar');
      b.setAttribute('aria-pressed',String(focusID===n.节点号));
      top.append(badge(n),el('small','',n.节点号),flag(n.已核));
      if(current && checked.has(n.节点号) && n.已核) top.append(el('small','accent','已核链上'));
      top.append(el('small','end',n.日期));
      b.append(top,el('b','',n.标题||n.项目名称||n.节点号),
        el('small','',join(n.发文层级,n.发文地区||n.实施地区,n.业务编号,n.标包,n.金额性质,n.金额?n.金额+(n.单位||''):'')));
      list.append(b);
    }
    if(hits.length>pageSize) {
      const flip=d=>{page+=d;paint();left.scrollIntoView();};
      const prev=button('上一页',()=>flip(-1)), next=button('下一页',()=>flip(1));
      prev.disabled=page===0; next.disabled=(page+1)*pageSize>=hits.length;
      pages.append(prev,el('span','',page+1+' / '+Math.ceil(hits.length/pageSize)),next);
    }
    inspect(right,nodes.get(focusID));
  }
  paint();
}
function inspect(panel,n) {
  panel.replaceChildren();
  if(!n){panel.append(el('p','empty','选择一条证据查看原文与关联'));return;}
  const top=el('div','bar');
  top.append(badge(n),el('b','',n.节点号),flag(n.已核),
    button('返回列表',()=>$('list').scrollIntoView(),'end back'));
  panel.append(top,el('h2','',n.标题||n.项目名称||n.节点号));
  const rows=related.标包.filter(r=>r.节点号===n.节点号);
  for(const r of rows) panel.append(el('p','accent',join(r.状态,r.下一步,r.复核原因)));
  if(n.问题?.length) panel.append(el('p','flag warn',show(n.问题)));
  if(n.金额) panel.append(el('p','amount',join(n.金额性质,n.金额+(n.单位||''),n.币种)));
  panel.append(pairs([
    ['地区',join(n.发文层级,n.发文地区)], ['业务编号',n.业务编号], ['日期',join(n.日期,n.动作)],
    ['项目',join(n.项目号,n.项目名称)], ['实施地区',n.实施地区], ['采购人',n.采购人],
    ['采购范围',join(n.年度,n.标包,n.轮次?'第 '+n.轮次+' 轮':'')], ['采购方式',n.采购方式],
    ['截止日',n.截止日], ['供应商',n.供应商], ['原始阶段',n.原阶段]
  ]));
  const edges=db.关联.filter(r=>(r.下游===n.节点号||r.上游===n.节点号) &&
    (!current || (scope.has(r.上游)&&scope.has(r.下游))));
  panel.append(el('h3','','上下游关联 · '+edges.length));
  if(!edges.length) panel.append(el('p','muted','当前范围未列关联，分组和排列顺序不证明资金来源。'));
  for(const r of edges) {
    const next=r.上游===n.节点号, id=next?r.下游:r.上游;
    const other=nodes.get(id);
    const item=el('div','edge');
    item.append(flag(r.已核&&n.已核&&other?.已核,'关系已核','关系待核'),
      el('small','', '　'+join(next?'下游':'上游',r.关系,r.关联号)),
      el('div','muted',join(r.定位,r.提出依据,show(r.问题))),jump(id,join(id,other?.标题)));
    if(r.原文短摘 || r.跨号依据) item.append(el('div','',join(r.原文短摘,r.跨号依据)));
    panel.append(item);
  }
  panel.append(el('h3','','原文短摘'),el('blockquote','',n.原文短摘||'暂无短摘，请核对原件。'),
    pairs([['证据定位',n.定位],['批次',n.来源批次],['台账记录',join(n.来源表,n.本地号)],
      ['原件定位',join(n.版本号,n.条款号)],['来源路径',n.链接],['原件摘要',n.原件摘要]]));
  if(!current) db.项目.forEach((p,i)=>{
    if(ids(p.节点号).includes(n.节点号)) {
      panel.append(button('查看项目 '+join('#'+(i+1),p.年度,p.项目名称,p.采购人,p.实施地区),()=>{
        $('project').value=String(i);selectProject();point(n.节点号);
      },'jump'));
    }
  });
}
$('stamp').textContent=join('离线快照',db.基准日?'基准日 '+db.基准日:'');
const project=$('project');
db.项目.forEach((p,i)=>option(project,join('#'+(i+1),p.年度,p.项目名称,p.实施地区,p.采购人,p.项目号),String(i)));
option(project,'全部项目及独立证据','-1');
project.addEventListener('change',selectProject);
['证据关联','资金核对','采购跟踪','待补证据'].forEach((name,i)=>{
  const b=button(name,()=>view(i));
  buttons.push(b); $('tabs').append(b);
});
selectProject();
"""
