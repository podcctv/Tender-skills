"""Local owner overview. Keep shared task state distinct from device-only observations."""
def _health_parser(sub):
    p=sub.add_parser('health',help='负责人全局任务与本机巡检健康看板')
    ops=p.add_subparsers(dest='health_cmd',required=True)
    ops.add_parser('selftest')
    ops.add_parser('demo').add_argument('--out',type=Path,required=True)
    show=ops.add_parser('show')
    show.set_defaults(offline=False,guest=False,space_id=None,table_id=None,tab_id=None,folder_id=None,
                      initial_id=None,preflight=None,previous=None,report_out=None,task=None)
    for k in ('workspace','sheet','facts','out','schedule','history'):
        show.add_argument('--'+k,type=Path,required=k not in ('schedule','history'))
    show.add_argument('--cadence',choices=['native','hourly','staggered'],default='hourly')


def _health_task(row,now,agent):
    status=row['状态']
    left=None
    if status=='执行中':
        left=int((_board_deadline(row['期限'])-now).total_seconds()//60)
    flag='已到期' if left is not None and left<=0 and _board_deadline(row['期限'])<=now else (
        '需续期' if left is not None and left<=65 else status)
    step={'已到期':'原端核权恢复，禁止重复领取','需续期':'原端先核在途及续期回执',
          '待验收':'负责人复核证据与缺口','受阻':'审查异常与补查依据','待发布':'待负责人决定范围和分配',
          '退回待补':'原端按缺口续查','待领取':'等待指定端确认','已通过':'保留历史与后续变化',
          '执行中':'按断点继续，核实剩余范围'}
    return dict(任务号=row['任务号'],地区=row['地区'],优先级=row['优先级'],状态=status,执行端=agent,
                关注项=flag,租期余分钟=left,建议=step.get(flag,'回读最新任务头'))


def _health_trend(con,scope):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='run_productivity'").fetchone():return []
    out=[]
    for end,raw in con.execute('SELECT closed,summary FROM run_productivity WHERE scope=? AND closed IS NOT NULL ORDER BY closed DESC,rowid DESC LIMIT 24',(scope,)):
        item=json.loads(raw)
        point={k:item.get(k) for k in ('新增尝试数','新增重复检索次数','新增证据数','有效推进组数','已闭合数','停滞组数','重开数')}
        _board_check(all(n is None or type(n) is int and n>=0 for n in point.values()),'采集指标异常')
        point.update(结束时间=datetime.fromtimestamp(end,_board_time().tzinfo).isoformat(),任务号=item['任务号'])
        out.append(point)
    return out


def _health_doc(now,tasks,events,trend,history,local,registered,seen,plan,demo=False):
    order=['已到期','受阻','需续期','待验收','退回待补','执行中','待领取','待发布','已通过']
    tasks=sorted(tasks,key=lambda t:(order.index(t['关注项']) if t['关注项'] in order else 9,t['优先级'],t['任务号']))
    actions=[]
    if local.get('执行窗口占用'):actions.append('本机正在巡检，仅作旁路观察。')
    if local.get('异常包同号冲突数') or local.get('待确认写入数'):actions.append('先核原请求与总表，禁止重复写入。')
    if history.get('连续定时限流次数'):actions.append('客户端发生限流，保留原计划并核对恢复通知。')
    if local.get('异常待回读包数'):actions.append('核对异常原包与总表回读，避免重新生成。')
    if any(t['关注项']=='已到期' for t in tasks):actions.append('到期任务先由原端核权，不直接改派。')
    if trend and trend[0].get('停滞组数'):actions.append('末次采样有停滞项，优先核对不同入口与遗漏子栏。')
    if not trend:actions.append('尚无可核的本机收尾样本，采集量未知。')
    if not history:actions.append('客户端触发记录未核实。')
    if not actions:actions.append('按最新任务头续查，待验收事项交负责人核对。')
    return dict(格式='运行健康-1',生成时间=now.isoformat(),虚构示例=demo,范围='总表任务及历史异常，运行和效率仅含当前设备',
                总表摘要前缀=seen,索引数=registered,任务=tasks,状态统计=dict(Counter(x['状态'] for x in tasks)),
                需关注数=sum(t['关注项'] in order[:5] for t in tasks),历史异常=events,本机收尾=trend,
                本机队列=local,运行样本=history,计划已核=plan,行动建议=actions,
                允许开工=False,总表已更改=False,自动验收=False)


def _health_live(a):
    facts=_auto_observation(a.facts)
    view=_checkup(a)
    user=_auto_identity(a,inspect_only=True)
    _board_check(view['角色']==user['角色']=='负责人','全局看板限已绑定负责人')
    root,_=_collab_home(readonly=True)
    now=_board_time()
    rows=board_read(a.sheet)
    state=_board_state(rows,user['表标识'])
    names={user['成员名']:'负责人','':'未分配'}
    tasks=[]
    for group in ('现状','待发'):
        for row in state[group].values():
            who=row['执行端']
            if who not in names:names[who]='采集端 %02d'%(len(names)-1)
            tasks.append(_health_task(row,now,names[who]))
    history=view['运行记录']
    history={k:history[k] for k in ('定时次数','定时成功次数','定时失败次数','补跑次数','定时限流次数',
                '连续定时限流次数','最近定时状态','最近定时开始','来源不明次数') if isinstance(history,dict) and k in history}
    local={k:view['本机巡检'].get(k) for k in ('执行窗口占用','待回读事件','异常待回读包数','异常包总表已见数',
                                           '异常包总表未见数','异常包同号冲突数')}
    local.update(待确认写入数=view.get('待确认写入数'))
    trend=[]
    if (root/'automation.sqlite3').exists():
        trend=_checkup_db(root,'automation.sqlite3',lambda con:_health_trend(con,_auto_scope(user)))
    _board_check(facts==_auto_observation(a.facts) and hashlib.sha256(a.sheet.read_bytes()).hexdigest()==
                 view['总表摘要']==facts['总表摘要'] and board_read(a.sheet)==rows,'取样期间输入变化，重新核对')
    return _health_doc(now,tasks,_issue_hotspots(state),trend,history,local,len(state['索引头']),
                       view['总表摘要'][:12],view.get('计划核对',{}).get('已核实'))


def _health_demo():
    from datetime import timedelta
    now=_board_deadline('2027-01-01T08:20:00+08:00')
    tasks=[]
    for i,(area,status,mins) in enumerate([
        ('浙江省/绍兴市','执行中',56),('浙江省/绍兴市/上虞区','待验收',0),('浙江省/绍兴市/柯桥区','受阻',0),
        ('浙江省/杭州市','执行中',-8),('江苏省/南京市','执行中',101),('广东省/深圳市','待领取',0),
        ('四川省/成都市','已通过',0),('浙江省/宁波市','待发布',0),('北京市/朝阳区','待发布',0),
        ('安徽省/合肥市','已通过',0),('湖北省/武汉市','待发布',0),('国家','已通过',0)]):
        row=dict(任务号='SIM-%02d'%(i+1),地区=area,优先级='P'+str(i//4),状态=status,期限=(now+timedelta(minutes=mins)).isoformat())
        tasks.append(_health_task(row,now,'未分配' if status=='待发布' else '负责人' if not i else '采集端 %02d'%i))
    trend=[dict(结束时间=(now-timedelta(hours=i,minutes=5)).isoformat(),任务号='SIM-01',新增尝试数=n,
                新增重复检索次数=r,新增证据数=m,已闭合数=c,有效推进组数=c+1,重开数=0,停滞组数=r)
           for i,(n,r,m,c) in enumerate([(9,1,6,3),(7,0,5,2),(6,2,2,1),(8,3,3,1),(5,1,4,2),(4,2,1,0)])]
    events=[dict(环节=k,代码=v,事件数=count,记录行数=count,涉及任务数=1,建议=hint)
            for k,v,count,hint in [('检索','SOURCE_BLOCKED',6,'按来源限制退避，复核其他公开栏目'),
            ('断点','EVIDENCE_MISSING',3,'核实原始摘要和备份，独立隔离恢复'),('巡检','EARLY_FINISH',2,'核对有效余秒与待办')]]
    return _health_doc(now,tasks,events,trend,dict(定时次数=9,定时成功次数=6,定时失败次数=2,补跑次数=1,
                       定时限流次数=1,最近定时状态='成功'),dict(执行窗口占用=False,待回读事件=0,待确认写入数=0,
                       异常待回读包数=1,异常包总表已见数=0,异常包总表未见数=1,异常包同号冲突数=0),27,'演练',True,True)


def _health_run(a):
    data=_health_live(a) if a.health_cmd=='show' else _health_demo()
    page=_health_html(data)
    result=dict(虚构示例=data['虚构示例'],任务数=len(data['任务']),需关注数=data['需关注数'],本机样本数=len(data['本机收尾']),
                允许开工=False,总表已更改=False)
    if a.health_cmd=='selftest':
        _board_check(len(data['任务'])==12 and data['需关注数']==4 and data['任务'][0]['关注项']=='已到期'
                     and '虚构演练' in page and 'SIM-12' in page and not data['自动验收'],'健康演练不符')
        return dict(result,状态='通过')
    out=a.out.absolute()
    _board_check(out.parent.resolve()==out.parent and out.parent.is_dir() and not out.is_relative_to(REF.parent),'请使用独立私有目录')
    if a.health_cmd=='show':
        _board_check(not out.is_relative_to(_collab_home(readonly=True)[0]),'请勿写入状态目录')
    out.mkdir(mode=0o700)
    write(out/'运行健康.json',data)
    with (out/'负责人运行健康看板.html').open('x',encoding='utf-8',newline='\n') as f:f.write(page)
    return dict(result,状态='已生成本机只读看板')

def _health_html(data):
    body=r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>低空经济政策 · 负责人运行健康看板</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f6;color:#173539;font:14px/1.6 system-ui,'Microsoft Yahei',sans-serif;font-variant-numeric:tabular-nums}
main,header>div{width:min(1280px,94%);margin:auto}header{background:#10373c;color:#fafdfc}header>div,.bar,.row{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}header>div{padding:23px 0}
h1,h2,p{margin:0}h1{font-size:24px;letter-spacing:1px}h2{font-size:16px}small,.dim,footer{font-size:12px;color:#566d73}header small{color:#bcdbd7}header b{background:#295359;padding:6px 12px;border-radius:6px}
.kpis,.gr{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:18px 0}.gr{grid-template-columns:1.55fr 1fr}.gr>*{min-width:0}
section,article{background:white;border:1px solid #dfe8e8;border-radius:12px;padding:19px 21px}article{padding:14px 19px}
strong{display:block;font:600 30px/1.35 system-ui;color:#08786d}article:nth-child(2) strong{color:#b4521e}
section>p{margin:7px 0 4px}.bar{margin:0 0 13px}.filters{display:flex;gap:8px;flex-wrap:wrap}
button,select,input{border:1px solid #d0ddde;border-radius:7px;background:white;color:inherit;font:inherit;padding:7px 11px;max-width:100%}button,select{cursor:pointer}button:hover{background:#e2f0ee}button.main{background:#096f64;border-color:#096f64;color:white}
.wrap{overflow:auto;max-height:425px}table{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap;font-size:13px}
th{position:sticky;top:0;background:#f0f5f5;color:#506971;font-weight:500}th,td{border-bottom:1px solid #edf1f1;padding:10px 12px}
tbody tr:hover{background:#f6faf9}.pill{color:#08756c;background:#e6f5f0;border-radius:5px;padding:4px 9px}.warn{color:#a14613;background:#ffeddd}
.note{display:flex;gap:10px;padding:8px 0;align-items:baseline}.note span{color:#0e7d71;font-weight:700}.row{margin-top:12px;gap:6px}.row>*{min-width:70px}
.chart{display:grid;grid-template-columns:72px 1fr 48px;align-items:center;gap:8px;margin:8px 0}
.track{height:9px;background:#eff3f4;border-radius:8px;overflow:hidden}.fill{height:100%;background:#19877b;border-radius:6px}
.chart b{text-align:right;font-weight:500}.key{display:flex;justify-content:space-between;gap:14px;border-bottom:1px solid #eef3f2;padding:7px 0}.key b{color:#096f64}
.mt{margin-top:16px}footer{padding:20px 0 34px}.empty{padding:16px;color:#596a70}
@media(max-width:820px){.kpis{grid-template-columns:repeat(2,1fr);gap:8px}.gr{grid-template-columns:1fr;gap:10px}h1{font-size:20px}section,article{padding:13px}button{padding:7px}input{width:100%}}
</style>
<header><div><div><small>低空经济政策　 /　负责人工作台</small><h1>采集运行健康看板</h1></div><div><b id="mode"></b>　<small id="time"></small></div></div></header>
<main><div class="kpis" id="cards"></div>
<div class="gr"><section><div class="bar"><h2>优先处理</h2><small>保留原分配与审批流程</small></div><div id="notes"></div></section>
<section><div class="bar"><h2>任务分布</h2><small>按最新任务头计数</small></div><div id="bars"></div></section></div>
<section><div class="bar"><h2>团队任务　<small id="count"></small></h2><div class="filters">
<input id="search" placeholder="搜索地区、任务号或执行端" aria-label="搜索地区、任务号或执行端" type="search">
<select id="status" aria-label="状态"><option value="">全部状态</option><option value="focus">需关注</option></select>
<select id="rank" aria-label="优先级"><option value="">全部优先级</option><option>P0</option><option>P1</option><option>P2</option></select>
<button id="clear">重置</button><button class="main" id="export">导出筛选结果</button></div></div><div class="wrap" id="tasks"></div></section>
<div class="gr"><section><div class="bar"><h2>本机单轮产出</h2><small>最近 24 个有断点的收尾样本</small></div><div id="trend" class="wrap"></div>
<p class="dim">首次至末次已核断点间的变化。新增证据、尝试和实际闭合分别统计。横线表示缺少可比观测。</p></section>
<section><h2>本机触发与队列</h2><div id="local"></div></section></div>
<section><div class="bar"><h2>历史异常热点</h2><small>前 12 组 · 已恢复说明和审计提示另计，历史频次不能代表当前积压</small></div><div class="wrap" id="events"></div></section>
<footer id="foot"></footer></main>
<script type="application/json" id="source">__DOCUMENT__</script>
<script>
const $=id=>document.getElementById(id),d=JSON.parse($('source').textContent),h=d.运行样本,q=d.本机队列;
const fmt=x=>x==null?'—':x===true?'是':x===false?'否':String(x);
function add(el,tag,str,cls){const x=document.createElement(tag);if(str!=null)x.textContent=fmt(str);if(cls)x.className=cls;el.append(x);return x}
function has(t){return ['需续期','已到期','受阻','待验收','退回待补'].includes(t.关注项)}
$('mode').textContent=d.虚构示例?'虚构演练 · 只读':'负责人 · 只读快照';
$('time').textContent=d.生成时间.replace('T',' ').slice(0,19)+' 北京时间';
$('foot').textContent=d.范围+'。执行端以本次化名显示。空白数据不代表已完成。该文件不会连接客户端或修改任务。';
for(const [label,num,msg] of [['任务总数',d.任务.length,'执行中 '+(d.状态统计.执行中||0)+'　待发布 '+(d.状态统计.待发布||0)],['需关注',d.需关注数,'租期、受阻、退回及待验收'],['原件索引',d.索引数,'按当前索引键去重'],['定时成功 / 定时总数',fmt(h.定时成功次数)+' / '+fmt(h.定时次数),'补跑 '+fmt(h.补跑次数)+'　定时限流 '+fmt(h.定时限流次数)]]){let box=add($('cards'),'article');add(box,'div',label);add(box,'strong',fmt(num));add(box,'small',msg)}
d.行动建议.forEach((s,i)=>{const line=add($('notes'),'div',null,'note');add(line,'span',String(i+1).padStart(2,'0'));add(line,'div',s)});
for(const [k,n] of Object.entries(d.状态统计)){add($('status'),'option',k);const row=add($('bars'),'div',null,'chart');add(row,'span',k);add(add(row,'div',null,'track'),'div',null,'fill').style.width=(100*n/d.任务.length)+'%';add(row,'b',n)}
function render(id,rows,cols){const wrap=$(id);wrap.replaceChildren();if(!rows.length){add(wrap,'div','暂无匹配记录','empty');return}
 const tab=add(wrap,'table'),head=add(add(tab,'thead'),'tr');for(const k of cols)add(head,'th',k);const body=add(tab,'tbody');
 for(const r of rows){const row=add(body,'tr');for(const k of cols){const cell=add(row,'td');if(k==='关注项')add(cell,'span',r[k],has(r)?'pill warn':'pill');else cell.textContent=fmt(r[k])}}}
const cols=['任务号','地区','优先级','执行端','状态','关注项','租期余分钟','建议'];let current=[];
function filter(){const word=$('search').value.trim().toLowerCase(),s=$('status').value,p=$('rank').value;
 current=d.任务.filter(t=>(!s||(s==='focus'?has(t):s===t.状态))&&(!p||t.优先级===p)&&[t.任务号,t.地区,t.执行端].join(' ').toLowerCase().includes(word));
 $('count').textContent=current.length+' / '+d.任务.length;render('tasks',current,cols);$('export').disabled=!current.length}
for(const id of ['search','status','rank'])$(id).addEventListener('input',filter);
$('clear').onclick=()=>{for(const id of ['search','status','rank'])$(id).value='';filter()};
$('export').onclick=()=>{
 const quote=v=>{let t=fmt(v);if(typeof v==='string'&&/^\s*[=+\-@\t\r\n]/.test(t))t="'"+t;return '"'+t.replace(/"/g,'""')+'"'};
 const rows=[['虚构示例',...cols],...current.map(t=>[fmt(d.虚构示例),...cols.map(k=>t[k])])];
 const url=URL.createObjectURL(new Blob(['\ufeff'+rows.map(r=>r.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
 const a=document.createElement('a');a.href=url;a.download=(d.虚构示例?'虚构演练_':'')+'任务筛选.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1200)};
filter();render('trend',d.本机收尾.map(t=>({...t,结束时间:t.结束时间.slice(5,16).replace('T',' ')})),['结束时间','任务号','新增尝试数','新增重复检索次数','新增证据数','有效推进组数','已闭合数','重开数','停滞组数']);
render('events',d.历史异常,['环节','代码','事件数','记录行数','涉及任务数','建议']);
for(const [k,v] of Object.entries({'计划已核':d.计划已核,'最近定时状态':h.最近定时状态,...q})){const row=add($('local'),'div',null,'key');add(row,'span',k);add(row,'b',fmt(v))}
</script></html>"""
    return body.replace('__DOCUMENT__',json.dumps(data,ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026'))
