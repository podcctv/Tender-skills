#!/usr/bin/env python3
"""离线生成待查任务，核对进度、版本及证据，导出分表。仅使用标准库。"""
import argparse,csv,hashlib,json,re,sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from collections import Counter

REF=Path(__file__).resolve().parents[1]/"references"
FIELDS={
'检索日志':'任务号 状态 入口 实际检索词 末页确认 候选数 已处置数 证据 失败原因 下一步',
'文件版本':'版本号 文件号 地区 标题 制发机关 本件文号 引用文号 文种 专项属性 成文 印发 公布 网页发布 施行 届满 状态 效力依据 原文链接 原件定位 正文 应取附件数',
'附件':'附件号 版本号 名称 角色 链接 状态 路径 定位 摘要值',
'条款':'条款号 版本号 附件号 位置 原文短摘 主体 行为 条件 例外',
'任务指标':'指标号 条款号 牵头单位 配合单位 动作 年份 指标 比较符 数值 单位 计划或实绩 累计口径',
'资金批次':'记录号 条款号 批次 对象 标准 上限 费用发生期 申报起止 地方截止 阶段 金额 单位',
'项目事件':'事件号 条款号 项目号 项目名称 采购人 标包 轮次 日期 阶段 金额 单位',
'引用关系':'关系号 起点版本 终点版本 关联类型 依据条款 引用日 结论 待补对象 证据',
'复核队列':'缺口号 对象 问题 状态 证据 责任人 下一步 复查日',
'售前研判':'研判号 条款号 政策事实 适配建议 待访谈事项 责任单位',
}
def read(p):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:raise ValueError('JSON 键重复 '+k)
            out[k]=v
        return out
    return json.loads(p.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
def write(p,o):
    with p.open('x',encoding='utf-8') as f:
        json.dump(o,f,ensure_ascii=False,indent=2)
        f.write('\n')
def validurl(s):
    try:
        if not isinstance(s,str) or any(c.isspace() for c in s):return False
        u=urlsplit(s)
        return u.scheme in ('https','http') and bool(u.hostname) and u.username is None
    except ValueError:return False
def iso(s):
    if not isinstance(s,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):return None
    return date.fromisoformat(s)
def present(x):
    return isinstance(x,str) and x.strip() not in ('','未知','待补','待查','待核','无','待填','-','—','null')
def count(x):return type(x) is int and x>=0
def digest(d):
    return hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:20]
def plan(a):
    keys={}
    for line in (REF/'search.md').read_text(encoding='utf-8').splitlines():
        if line.startswith('| Q-'):
            k,dirn,terms,note=[s.strip() for s in line.strip('|').split('|')]
            keys[k]=(dirn,terms)
    keys['X1']=('综合文件','政府工作报告 / 重大项目计划 / 专项资金 / 规划纲要')
    keys['X2']=('时效核验','现行有效文件目录 / 规范性文件清理结果 / 修改 / 废止 / 续期')
    start,end=iso(a.start),iso(a.as_of)
    if not start or not end or start>end: raise ValueError('日期须为 YYYY-MM-DD 且起点不晚于基准日')
    nodes={}
    for s in a.region:
        parts=[p.strip() for p in s.split('/')]
        if any(not p for p in parts): raise ValueError('地区路径含空层级')
        if parts[0]=='国家':parts=parts[1:]
        nodes['国家']=None
        for i in range(len(parts)):nodes['/'.join(parts[:i+1])]=None
    groups=list(dict.fromkeys(a.group+['X1','X2']))
    if set(groups)-keys.keys():raise ValueError('未知检索组 '+str(sorted(set(groups)-keys.keys())))
    if len(nodes)*len(groups)>10000:raise ValueError('本次规模超过1万组合，请拆为多个区域批次')
    tasks=[]
    for node in sorted(nodes):
        for g in sorted(groups):
            tasks.append(dict(任务号=f'S{len(tasks)+1:04}',地区=node,检索组=g,方向=keys[g][0],种子词=keys[g][1]))
    base={'模式':a.mode,'开始':a.start,'基准日':a.as_of,'时区':'Asia/Shanghai','主题':a.topic,'地区与检索组':tasks}
    scope=digest(base)
    data={'范围号':scope,**{k:[] for k in FIELDS}}
    for t in tasks:
        row=dict.fromkeys(FIELDS['检索日志'].split(),None)
        row.update(任务号=t['任务号'],状态='未查',末页确认=False)
        data['检索日志'].append(row)
    a.out.mkdir(parents=True,exist_ok=False)
    write(a.out/'plan.json',dict(范围号=scope,**base))
    write(a.out/'results.json',data)
    return dict(范围号=scope,地区数=len(nodes),计划组合=len(tasks),状态='仅排程，尚未联网检索',目录=str(a.out))

def audit(plan,data):
    errors=[]
    def flag(tag,detail): errors.append(str(tag)+'｜'+detail)
    def need(row,tag,fields):
        bad=[k for k in fields.split() if not present(row.get(k))]
        if bad:flag(tag,'缺少 '+'、'.join(bad))
    def checkday(v,tag,k):
        if not v:return None
        try:
            y=iso(v)
            if y:return y
        except ValueError:pass
        flag(tag,k+' 日期无法精确核对')
    scope=plan.get('范围号')
    if not scope or scope!=digest({k:v for k,v in plan.items() if k!='范围号'}) or scope!=data.get('范围号'):
        raise ValueError('计划被改动或范围号不一致，停止混批。')
    end=iso(plan['基准日'])
    tasks={r['任务号']:r for r in plan['地区与检索组']}
    if not tasks or len(tasks)!=len(plan['地区与检索组']):raise ValueError('计划任务为空或重复')
    indexes={}
    for table,cols in FIELDS.items():
        rows=data.get(table)
        if not isinstance(rows,list) or not all(isinstance(r,dict) for r in rows):
            raise ValueError('缺表或行格式错误 '+table)
        key=cols.split()[0]
        idx=indexes[table]={}
        for i,r in enumerate(rows,1):
            ident=r.get(key)
            if not present(ident):flag(table+str(i),'缺少'+key);continue
            if ident in idx:flag(ident,table+'主键重复')
            idx[ident]=r
    logs=indexes['检索日志']
    repetitions=Counter(r.get('任务号') for r in data['检索日志'] if present(r.get('任务号')))
    for key in sorted(set(tasks)^set(logs)):flag(key,'计划与日志不匹配')
    done=zero=found=0
    for k,t in tasks.items():
        if k not in logs or repetitions[k]!=1:continue
        r=logs[k];status=r.get('状态')
        if status not in ['已查','零结果']:
            flag(k,str(status)+'，保留未完组合');continue
        n=len(errors)
        need(r,k,'实际检索词 证据')
        if not validurl(r.get('入口')):flag(k,'缺少实际来源网址')
        if r.get('末页确认') is not True:flag(k,'缺末页或区间终点证据')
        a,b=r.get('候选数'),r.get('已处置数')
        if not count(a) or not count(b) or a!=b or (status=='零结果')!=(a==0):
            flag(k,'候选数、处置数或零结果状态异常')
        if n==len(errors):
            done+=1;zero+=int(a==0);found+=a
    if found and not any(data[t] for t in ('文件版本','复核队列')):
        flag('候选','已有命中但没有版本或排除记录')
    versions=indexes['文件版本'];attachments=indexes['附件'];clauses=indexes['条款']
    def link(k,target,tbl):
        if not present(target) or target not in indexes[tbl]:
            flag(k,'未能定位'+tbl+'记录 '+str(target));return {}
        return indexes[tbl][target]
    nums=Counter(); located=Counter()
    for k,r in attachments.items():
        v=r.get('版本号')
        if link(k,v,'文件版本'):nums[v]+=1
        need(r,k,'名称 角色')
        if r.get('状态')!='已核':flag(k,'附件待核')
        else:
            need(r,k,'路径 定位')
            if not validurl(r.get('链接')):flag(k,'缺附件链接或宿主页')
            if not re.fullmatch('[0-9a-fA-F]{64}',str(r.get('摘要值',''))):flag(k,'缺合法的原件摘要值')
    for k,r in clauses.items():
        v=r.get('版本号')
        if link(k,v,'文件版本'):located[v]+=1
        need(r,k,'位置 原文短摘')
        if r.get('附件号'):
            ax=link(k,r['附件号'],'附件')
            if ax.get('版本号')!=v:flag(k,'附件与条款所属版本不同')
    for k,r in versions.items():
        need(r,k,'文件号 地区 标题 制发机关 文种 原件定位')
        if not validurl(r.get('原文链接')):flag(k,'缺正式来源链接')
        if r.get('正文')!='完整' or not located[k]:flag(k,'正文不全或未定位条款')
        if not count(r.get('应取附件数')) or nums[k]!=r.get('应取附件数'):flag(k,'附件应取数不详或数量不符')
        s=checkday(r.get('施行'),k,'施行');e=checkday(r.get('届满'),k,'届满')
        if s and e and e<s:flag(k,'施行晚于届满')
        if r.get('状态') not in ('现行有效','现行','有效','待施行','历史','已废止','部分修改'):flag(k,'状态待核或未知')
        elif r.get('状态')=='待施行' and (not s or s<=end):flag(k,'待施行状态与日期不符或缺施行日')
        else:need(r,k,'效力依据')
        if r.get('状态') in ('现行','现行有效','有效'):
            if re.search('未标示废止|未发现废止|未见废止|未查到废止|未找到废止',str(r.get('效力依据'))):
                flag(k,'不能仅凭未见废止确认效力，请复核')
            if (s and s>end) or (e and e<end) or re.search('草案|征求意见稿',str(r.get('标题'))+str(r.get('文种'))):
                flag(k,'现行结论与时间或文种冲突')
    for table in ('任务指标','资金批次','项目事件','售前研判'):
        for k,r in indexes[table].items():
            link(k,r.get('条款号'),'条款')
            if table=='任务指标':need(r,k,'计划或实绩')
            if table in ('资金批次','项目事件'):need(r,k,'阶段')
            if table=='售前研判':need(r,k,'政策事实 适配建议 待访谈事项')
            if r.get('金额') is not None or r.get('数值') is not None:need(r,k,'单位')
    for k,r in indexes['引用关系'].items():
        v1,v2=r.get('起点版本'),r.get('终点版本')
        if r.get('结论')!='已核':flag(k,'关系仍待补或待核');continue
        origin=link(k,v1,'文件版本');link(k,v2,'文件版本')
        cited=checkday(r.get('引用日'),k,'引用日')
        if r.get('关联类型') in ('引用','制定依据','实施依据','落实','申报依据','明示引用','执行依据'):
            start=checkday(origin.get('施行'),k,'上游施行')
            stop=checkday(origin.get('届满'),k,'上游届满')
            if not cited or not start:flag(k,'请核引用时点及上游版本依据')
            elif start>cited or (stop and stop<cited):flag(k,'引用时点与上游文件实施期不符，需核历史版本')
        cl=link(k,r.get('依据条款'),'条款')
        if v1==v2 or cl.get('版本号') not in (v1,v2):flag(k,'关系端点或依据条款错配')
        need(r,k,'关联类型 证据')
        if r.get('关联类型') in ('同主题','相似','推测','主题相关'):flag(k,'仅同主题不足以确认关系')
    for k,r in indexes['复核队列'].items():
        need(r,k,'对象 问题 状态 证据')
        if r.get('状态') not in ('已复核','有据排除','已归并'):
            flag(k,'缺口未关闭');need(r,k,'下一步')
    return {'范围号':scope,'计划组合':len(tasks),'日志字段满足组合':done,'其中零结果':zero,'未齐组合':len(tasks)-done,
            '各表行数':{k:len(data[k]) for k in FIELDS},'提示数':len(errors),'提示':errors,
            '说明':'仅检查记录结构及部分冲突。未核对在线原件、实际分页、附件字节和法律效力。结果须复核，不代表完成全量或通过验收。'}

def csvval(v):
    if not isinstance(v,str):return v
    return "'"+v if v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n')) else v
def export(folder,plan,data,report):
    folder.mkdir(parents=True,exist_ok=False)
    write(folder/'audit.json',report)
    for n,(name,fields) in enumerate(FIELDS.items(),1):
        rows=data[name];cols=fields.split()
        if name=='检索日志':
            ts={t['任务号']:t for t in plan['地区与检索组']}
            rows=[{**t,**ts.get(t.get('任务号'),{})} for t in rows]
        cols+=sorted({k for r in rows for k in r}-set(cols))
        with (folder/f'{n:02}_{name}.csv').open('x',encoding='utf-8-sig',newline='') as f:
            out=csv.writer(f);out.writerow([csvval(v) for v in cols])
            for row in rows:out.writerow([csvval(row.get(c)) for c in cols])
def main():
    par=argparse.ArgumentParser(description=__doc__)
    sub=par.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('plan')
    p.add_argument('--region',action='append',required=True);p.add_argument('--group',action='append',required=True)
    p.add_argument('--start',required=True);p.add_argument('--as-of',required=True);p.add_argument('--topic',required=True)
    p.add_argument('--mode',choices=['topic','delta','backfill','recheck'],default='topic')
    p.add_argument('--out',type=Path,required=True)
    q=sub.add_parser('audit');q.add_argument('folder',type=Path);q.add_argument('--export',type=Path)
    sub.add_parser('fields')
    a=par.parse_args()
    try:
        if a.cmd=='fields':info={t:s.split() for t,s in FIELDS.items()}
        elif a.cmd=='plan':info=plan(a)
        else:
            scope=read(a.folder/'plan.json');rows=read(a.folder/'results.json')
            info=audit(scope,rows)
            if a.export:export(a.export,scope,rows,info)
        print(json.dumps(info,ensure_ascii=False,indent=2))
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as e:par.error(str(e))
if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    main()
