"""Project one local CLI observation onto a small, non-authorizing, closed vocabulary."""


def _briefing_parser(sub):
    p=sub.add_parser('briefing',allow_abbrev=False,help='本地只读，压缩巡检 JSON，不授予任何操作许可')
    p.add_argument('action',nargs='?',default='summarize',choices=('summarize','selftest'))
    p.add_argument('--input',type=Path,help='单个 UTF-8 JSON 普通文件，省略时从标准输入读取')


def _briefing_read(path):
    import json, math, os, sys
    limit=8*1024*1024

    def unique(items):
        obj=dict(items)
        if len(obj)!=len(items):raise ValueError()
        return obj

    def finite(text):
        value=float(text)
        if not math.isfinite(value):raise ValueError()
        return value

    try:
        if path is None:
            raw=getattr(sys.stdin,'buffer',sys.stdin).read(limit+1)
            if isinstance(raw,str):raw=raw.encode('utf-8')
        else:
            if '://' in str(path) or ':' in str(path)[len(path.drive):]:raise ValueError()
            file=_evidencecare_path(path)
            before=file.stat()
            if before.st_size>limit:raise ValueError()
            with file.open('rb') as stream:
                if not os.path.samestat(before,os.fstat(stream.fileno())):raise ValueError()
                raw=stream.read(limit+1)
            after=file.stat()
            if not os.path.samestat(before,after) or before.st_mtime_ns!=after.st_mtime_ns or len(raw)!=before.st_size:
                raise ValueError()
        if len(raw)>limit:raise ValueError()
        text=raw.decode('utf-8-sig')
        # Exclude only the terminal print() line ending, preserving the original whitespace.
        if text.endswith('\n'):text=text[:-2] if text.endswith('\r\n') else text[:-1]
        source=json.loads(text,object_pairs_hook=unique,parse_constant=finite,parse_float=finite)
        if not isinstance(source,dict) or not source:raise ValueError()
        return source,len(text)
    except (OSError,ValueError,AttributeError,OverflowError,RecursionError,TypeError):
        raise ValueError('摘要读取失败。仅支持单个非空 UTF-8 JSON 对象，最多 8 MiB。核对原命令退出码与文件。') from None


_briefing_flags=set(('允许开工 允许采集 允许上传 允许写入 允许写表 允许提交 允许直接写表 允许直接写总表 '
    '允许直接上传 允许直接移动 允许自动验收 允许自动派单 允许自动扩围 允许直接采集 允许新增归档候选 '
    '允许自动重发 允许跳过 直接写入许可 授予执行权 可签发 仅限核准清单 仅限指定操作 禁止自动评判 '
    '允许自动恢复 仅为指引 整批验收 总表已更改 已移动').split())
_briefing_orders=('暂停采集','恢复常规','优先归档','指定补查','批量归档','连续采集')
_briefing_jobs=('待领取','执行中','待验收','已通过','受阻','退回待补','未匹配或需指定具体任务')
_briefing_windows=('核对原票或待复验','核对授权范围内待办','指令已到期，等待负责人复核','保留指令收尾时间',
                   '仅限对账，本轮无未结原票','本轮达到限额','等待退避','检索总次数已达上限','本轮无可执行项，保持原范围')
_briefing_cycle=('收尾','待取得栏目许可','待归档','待复验','核对原票','暂停对账','保留收尾时间',
                 '原票不明，保留现场','本清单已处理')+_briefing_windows
_briefing_usage=('未设置','首次运行','上期用量已核','用量待核','达到用量阈值')
_briefing_auto=('未见本人当前试点，禁止转为普通采集','本指令须按试点流程提供原计划与实际运行记录',
    '该触发或小时已核，禁止重复开轮','试点计划、身份、运行记录或用量未核，保留原状',
    '用量待核','达到用量阈值','试点已到期','本机已有巡查在执行','本人多项执行中，暂停并核对分配','先核实在途写入，禁止再次发起',
    '负责人已暂停本任务，保留旧票及待办，先核实回执','等待总表确认','等待登记','无分配，结束本轮',
    '等待领取确认','等待恢复确认','等待续期确认','断点异常，保留原件并暂停本任务','待核旧批次，禁止另建',
    '续做本人任务','有效窗口不足，先收尾','客户端实际窗口已结束，请收尾','指令余时不足，保留断点并收尾',
    '原批次或清单待核，禁止开始','本清单无待办，核对批量报告，禁止扩采','指定主件已登记，历史缺证仍在，等待补查指令',
    '已结束本机本轮','仍有可执行项，先续查或说明暂停原因','窗口仍充足，核实实际暂停原因')+_briefing_windows


def _briefing_kind(d):
    # tick/resume have no dependable discriminator. Do not infer a grant or invent one.
    kinds=[]
    if d.get('skill')=='low-altitude-policy' and 'active_version' in d:kinds.append('preflight')
    if '检查方式' in d or {'离线通过','检查'}<=d.keys():kinds.append('checkup')
    if {'任务','当前指令数'}<=d.keys():kinds.append('order show')
    if {'需先处理','允许直接移动'}<=d.keys():kinds.append('shelf inspect')
    if {'动作','本轮调度','明细'}<=d.keys():
        if '下批待批准' in d or '口径' in d:kinds.append('cycle report')
        elif '有效余秒' in d:kinds.append('cycle next')
    if '运行号' in d and '已结束' in d:kinds.append('auto finish')
    elif '允许开工' in d and ('运行号' in d or '跳过试点' in d or '试点启动' in d or d.get('状态')=='本机已有巡查在执行'):
        kinds.append('auto tick/resume')
    return kinds[0] if len(kinds)==1 else '未识别'


def _briefing_scan(d,out,alerts):
    """Scan the whole tree, including the last detail. Never copy arbitrary keys or text."""
    import re
    root={};nested={}
    signals={'在途记录号':'写入在途','在途回读':'写入在途','本机在途文件':'写入在途','阻塞原因':'有阻塞',
             '阻塞':'有阻塞','停止原因':'调度停止','报告提醒':'报告待核','统计提醒':'统计待核',
             '异常同步提醒':'异常同步未核实','导航提醒':'导航待核','归档提醒':'归档待核',
             '入库诊断提示':'入库诊断待核','归档提示':'归档待核','冲突任务':'任务冲突',
             '待投递或核对':'原业务包待核','异常待投递':'异常包待核','失效待核':'有失效项',
             '待核原票':'原票待核','未决传输数':'传输未决','待确认写入数':'写入待确认','待回读事件':'事件待回读',
             '异常待回读包数':'异常包待核','异常包同号冲突数':'异常包冲突','上次上传恢复数':'原上传待核',
             '上次未入索引数':'原目录未对账','未入索引数':'实物未入索引','历史缺证数':'历史缺证',
             '需人工数':'需人工','未批准公开数':'公开许可待核','窗口不足':'只可收尾','执行窗口占用':'窗口占用',
             '计划暂停':'计划暂停','定时失败次数':'样本有失败','定时限流次数':'样本有限流',
             '来源不明次数':'触发来源不明','定时长间隔数':'样本有长间隔','暂缓条件':'暂缓派单',
             '需先处理':'目录阻塞','上轮网页待核':'网页待核','异常补偿':'受阻待核','待恢复数':'原票待核'}
    stack=[d]
    while stack:
        obj=stack.pop()
        if isinstance(obj,list):
            stack.extend(x for x in obj if isinstance(x,(list,dict)))
            continue
        for k,v in obj.items():
            if isinstance(v,(dict,list)):stack.append(v)
            if k in _briefing_flags:
                value=v if type(v) is bool else None
                if value is None:alerts.add('许可标志不明')
                if value and k in ('允许上传','允许采集','允许写入','允许写表','允许直接写表','允许直接写总表',
                                   '允许直接上传','直接写入许可','授予执行权','总表已更改','已移动','允许直接移动'):
                    alerts.add('原操作标志须单独核实')
                if obj is d:root[k]=value
                elif k in nested and nested[k] is not value:
                    nested[k]=None
                    alerts.add('子项标志冲突')
                else:nested[k]=value
            elif k.startswith(('允许','禁止','仅限')) or k.endswith('许可'):
                alerts.add('另有权限条件')
            if k in signals and v:alerts.add(signals[k])
            if k in ('成功','success','ok','已核前缀','已核实','提示词逐字一致','有效期内','历史范围完整') and v is not True:
                alerts.add(k+'未确认')
            if k in ('error','errors','errorCode','error_code','错误','错误码','异常','失败','failure','fatal','exception') and v:
                alerts.add('原输出含错误或异常')
            if k in ('exit_code','returncode','退出码') and (type(v) is not int or v!=0):
                alerts.add('原命令退出码错误或不明')
            if k in ('blocked','blockers','pending','inflight','in_flight','未决','在途','阻塞项','待确认','未核实') and v:
                alerts.add('在途、阻塞或未核实')
            if k in ('warning','warnings','警告','告警') and v:alerts.add('原输出含警告')
            if k in ('状态','status','最近定时状态','归档状态') and not isinstance(v,str):alerts.add('状态或动作未识别')
            if k in ('状态','status','最近定时状态','归档状态') and isinstance(v,str):
                if re.search(r'失败|错误|异常|冲突|拒绝|不明|未通过|受阻|未获准|error|fail|denied',v,re.I):
                    alerts.add('有异常状态')
                if re.search(r'暂停|阻塞|待核|未决|在途|不确定|未知|隔离|待复验|核对原票|blocked|pending|unknown',v,re.I):
                    alerts.add('有暂停或待核项')
    if root:out['原标志']=root
    for k,v in list(nested.items()):
        if k in root:
            if v is root[k]:del nested[k]
            else:alerts.add('主项与子项标志冲突')
    if nested:out['子项标志']=nested


def _briefing_version(d,out,alerts):
    import re
    status=d.get('status')
    versions={}
    for k in ('local','remote','installed','active_version'):
        v=d.get(k)
        if isinstance(v,str) and re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}',v):
            out[k]=v
            versions[k]=tuple(map(int,v.split('.')))
        elif v is not None:alerts.add('版本字段异常')
    old,remote,active=(versions.get(k) for k in ('local','remote','active_version'))
    out['status']=status if status in ('current','updated','offline','unavailable','held','local_newer') else '未识别'
    out['selftest']=d.get('selftest') if d.get('selftest') in ('passed','failed') else '未核实'
    if out['selftest']!='passed':alerts.add('自检未通过或不明')
    if not (active and old and d.get('installed',d.get('local'))==d['active_version'] and
            ((status=='updated' and remote==active and old<active) or
             (active==old and ((status in ('offline','unavailable') and remote is None) or
              (status=='current' and old==remote) or (status=='held' and remote and old<remote) or
              (status=='local_newer' and remote and old>remote))))):
        alerts.add('预检状态与版本待核')
    if status in ('offline','unavailable'):alerts.add('远端未核实')
    if status=='held':alerts.add('保留回退限制')
    if status=='updated':alerts.add('须重读生效任务正文')
    if not all(isinstance(d.get(k),str) and d[k].strip() for k in ('target','instructions_path','instructions')):
        alerts.add('安装信息或任务正文缺失')
    out['核对']='仅原输出自报，另核本机版本与任务正文'


def _briefing_project(d):
    from collections import Counter
    kind=_briefing_kind(d)
    out={'来源推断':kind,'边界':'只读摘要，不代替原凭证，不授予开工、采集、上传或写表许可。操作前核对原输出和实时条件。'}
    alerts=set()
    _briefing_scan(d,out,alerts)

    def group(source,key):
        item=source.get(key)
        if isinstance(item,dict):return item
        if key in source:alerts.add('字段结构异常')
        return {}

    def items(source,key):
        value=source.get(key)
        if isinstance(value,list):return value
        if key in source:alerts.add('列表结构异常')
        return []

    def enum(value,options):
        if value in options:return value
        alerts.add('状态或动作未识别')
        return '未识别'

    def fields(source,ints='',bools='',lists=''):
        result={}
        for key in ints.split():
            if key not in source:continue
            n=source[key]
            signed=key in ('指令余秒','实物净变化','索引净变化')
            if type(n) is int and (-99999999 if signed else 0)<=n<=99999999:result[key]=n
            else:
                if n is not None:alerts.add('计数或时间异常')
                result[key]=None
        for key in bools.split():
            if key not in source:continue
            value=source[key]
            result[key]=value if type(value) is bool else None
            if value is not None and type(value) is not bool:alerts.add('标志类型异常')
        for key in lists.split():
            if key in source:result[key+'条数']=len(items(source,key)) if isinstance(source[key],list) else None
            if key in source and result[key+'条数'] is None:alerts.add('列表结构异常')
        return result

    def require(source,keys):
        if any(k not in source or source[k] is None for k in keys.split()):alerts.add('关键字段缺失')

    if '跳过试点' in d:
        out.update(fields(d,bools='跳过试点 指令已到期 原计划原为停用 建议恢复原暂停'))
        if d['跳过试点'] is not False:alerts.add('跳过试点，禁止开启新业务')
    if '用量判断' in d:
        out['用量判断']=enum(d['用量判断'],_briefing_usage)
        if out['用量判断'] in ('用量待核','达到用量阈值'):alerts.add('用量受限，禁止开启新业务')
    if kind=='auto tick/resume' or '试点启动' in d:
        out['含试点启动记录']='试点启动' in d
        if '试点启动' in d:
            start=group(d,'试点启动')
            hour=start.get('第几小时')
            if type(hour) is not int or not 1<=hour<=24:
                alerts.add('试点小时待核，禁止开启新业务')
                hour=None
            mode=enum(start.get('模式'),('仅对账','按指令'))
            hint=enum(start.get('用量判断'),_briefing_usage)
            out['试点启动']=dict(第几小时=hour,触发来源=enum(start.get('触发来源'),('定时','补跑')),模式=mode,用量判断=hint)
            if mode=='仅对账' or hint in ('用量待核','达到用量阈值'):alerts.add('仅核原票，禁止开启新业务')
            if d.get('跳过试点'):alerts.add('试点标志冲突')
    if kind=='未识别':
        alerts.add('来源不明或结构冲突，停止并核对原件')
    elif kind=='preflight':
        _briefing_version(d,out,alerts)
    elif kind=='shelf inspect':
        require(d,'实物数 未入索引数 需先处理 允许直接移动 已移动 总表已更改')
        if not isinstance(d['需先处理'],list):alerts.add('列表结构异常')
        out.update(fields(d,'实物数 未入索引数 旧标题目录总数 含未登记实物旧标题目录数'))
        known=('网页待核销','未入索引','旧路径待核','未知路径','单个政策目录超过20件','目标路径冲突',
               '索引与旧路径或目标冲突','有执行中任务，须另核独占维护时段','有未决总表写入')
        out['需先处理']=sorted(set(enum(v,known) for v in items(d,'需先处理')))
        classes=group(d,'分类')
        out['分类']=fields(classes,'网页待核销 未入索引 旧目录已登记 国家目录已登记 旧路径待核 未知路径')
        if len(out['分类'])!=len(classes):alerts.add('目录分类待核')
        if '有未决总表写入' in out['需先处理']:alerts.add('写入待确认')
    elif kind=='order show':
        require(d,'当前指令数 任务 允许开工 允许直接写表 总表已更改')
        out.update(fields(d,'当前指令数',lists='任务'))
        states=Counter();orders=Counter();events=Counter()
        for job in items(d,'任务'):
            if not isinstance(job,dict):
                alerts.add('任务结构异常')
                continue
            require(job,'状态')
            states[enum(job.get('状态'),_briefing_jobs)]+=1
            if '指令' not in job:alerts.add('指令字段缺失')
            if job.get('指令') is None:continue
            mode=enum(job['指令'],_briefing_orders)
            orders[mode]+=1
            if mode=='暂停采集':alerts.add('有暂停指令')
            detail=group(job,'指令后同任务记录')
            require(detail,'原件登记数 异常记录数 续期数')
            for key,n in fields(detail,'原件登记数 异常记录数 异常明细数 续期数').items():
                if n is not None:events[key]+=n
        if sum(orders.values())!=d.get('当前指令数'):alerts.add('指令数不符')
        if events['异常记录数']:alerts.add('指令后有异常')
        out.update(任务状态=dict(states),指令分布=dict(orders),指令后同任务记录=dict(events))
    elif kind=='checkup':
        if '离线通过' in d:
            out.update(fields(d,bools='离线通过 已连接客户端'))
            checks=group(d,'检查')
            out['未过项数']=sum(v!='通过' for v in checks.values())
            if not checks or d['离线通过'] is not True or out['未过项数']:alerts.add('离线自检未通过或不明')
            alerts.add('离线未核在线运行')
        else:
            require(d,'允许开工 允许直接写总表')
            out['检查方式']=enum(d.get('检查方式'),('仅检查接入条件','已绑定端只读比对'))
            if out['检查方式']=='仅检查接入条件':
                out.update(fields(d,bools='位置和初始化记录一致 唯一收件目录 客户端报告可归档 客户端报告可投递'))
                alerts.add('身份与登记未核实')
            else:
                require(d,'总表数据行 任务状态 本机巡检 定时计划 运行记录')
                out.update(fields(d,'总表数据行 待发布数 索引记录数 本人在办数 待确认写入数',
                                  '本人已登记 本人任务 计划暂停 报告已生成'))
                out['任务状态']=enum(d.get('任务状态'),_briefing_jobs)
                if '租期' in d:
                    out['租期']=enum(d['租期'],('期限内','已到期，须按原流程重新核权'))
                    if out['租期']!='期限内':alerts.add('租期待核')
                local=group(d,'本机巡检')
                out['巡检']=fields(local,'待回读事件 异常待回读包数 异常包总表未见数 异常包同号冲突数 历史缺证数 可执行数 受限待核数','执行窗口占用')
                marks={'本机无巡检日志':'无巡检日志','已核登记范围与本地快照':'已核登记范围与本地快照',
                       '正在巡检，仅旁路读取，不核算变化中的批次':'巡检中，仅旁读',
                       '无本人在办任务或任务已换手，不读取其他批次':'无本人在办或已换手',
                       '本机尚无此轮登记，保留原副本待核':'未登记，保留原副本'}
                mark=local.get('断点')
                out['巡检']['断点']=marks.get(mark,'未核实，保留原状') if isinstance(mark,str) else '未核实，保留原状'
                if out['巡检']['断点']!='已核登记范围与本地快照':alerts.add('断点未核')
                schedule=group(d,'计划核对')
                out['计划']=fields(schedule,bools='已核实 提示词逐字一致 清单完整',lists='差异列表')
                if schedule.get('已核实') is not True or schedule.get('差异列表') or not isinstance(d.get('定时计划'),dict):
                    alerts.add('计划未核实')
                if isinstance(d.get('定时计划'),dict):out['计划'].update(fields(d['定时计划'],'周期分钟'))
                history=d.get('运行记录')
                if not isinstance(history,dict):history={}
                if history.get('历史范围完整') is not True:alerts.add('历史不完整或未核实，仅按样本统计')
                sample=fields(history,'定时次数 定时成功次数 定时失败次数 定时限流次数 连续定时失败次数 连续定时限流次数 定时长间隔数 来源不明次数 手动次数 补跑次数',
                              '已见定时触发 已见定时成功 历史范围完整')
                if '最近定时状态' in history:
                    sample['最近定时状态']=enum(history['最近定时状态'],('成功','失败','执行中','取消','未知'))
                    if sample['最近定时状态']!='成功':alerts.add('最近定时未确认成功')
                if history.get('最近定时错误码') is not None:
                    sample['最近错误']=enum(history['最近定时错误码'],('automation-rate-limited','restart_interrupted','其他','未提供'))
                out['定时样本']=sample
                if history.get('已见定时成功') is not True:alerts.add('未确认定时成功')
    elif kind.startswith('auto '):
        require(d,'状态')
        out['状态']=enum(d.get('状态'),_briefing_auto)
        if out['状态'] in ('用量待核','达到用量阈值','试点已到期','仅限对账，本轮无未结原票'):
            alerts.add('本轮禁止开启新业务')
        if d.get('阻塞') or d.get('在途记录号'):alerts.add('保留原件，禁止开启新业务或重发')
        if kind=='auto finish':
            require(d,'已结束 总表已更改')
            out.update(fields(d,'本区可执行数','已结束 重复结束 报告已生成'))
            if d.get('已结束') is not True:alerts.add('尚未结束')
            if d.get('原暂停原因'):
                out['暂停原因']=enum(d['原暂停原因'],('窗口不足','客户端限制','等待回执','网络异常','权限异常','证据冲突','网页转换待核','用户暂停'))
            if d.get('重复结束') is True:alerts.add('重复结束，沿用原回执')
        else:
            require(d,'允许开工')
            if d.get('允许开工') is not True:alerts.add('未获开工许可')
            else:
                require(d,'任务 窗口核对 协作步骤')
                if out['状态']!='续做本人任务':alerts.add('开工与状态矛盾')
            if out['状态']=='本机已有巡查在执行':alerts.add('窗口占用')
            if '断点状态' in d:out['断点']=enum(d['断点状态'],('待核旧批次','未登记','已登记','复用原批次'))
            if '协作步骤' in d:
                step=group(d,'协作步骤')
                out['原协作提示']=enum(step.get('动作'),('核实在途写入','先确认原业务包','回读或投递原异常包',
                    '按状态处理，禁止新采集','核对本轮范围与原批次','执行 cycle next，逐件回读后再取下一步',
                    '按固定清单执行 intake next 并逐件复验','指定补查','核对指定主件','先查重合格原件','原范围续查，逐件反馈'))
        out.update(fields(d,'可执行数 受限待核数 历史缺证数 异常待回读包数 待评判数','连续采集 批量归档 本段结束前申请续期',
                          '待投递或核对 异常待投递 失效待核 到期任务 待逐件核对 归档隔离 上轮网页待核'))
        if '在途记录号' in d:
            token=d['在途记录号']
            out['写入在途']=False if token is None else True if isinstance(token,str) and token.strip() else None
            if out['写入在途'] is None:alerts.add('在途标志不明')
        if '窗口核对' in d:
            clock=group(d,'窗口核对')
            require(clock,'有效余秒 窗口不足')
            out['窗口']=fields(clock,'有效余秒 收尾预留秒 心跳建议秒后 客户端预算余秒','窗口不足')
            if clock.get('窗口不足') is not False and d.get('允许开工') is True:alerts.add('开工与窗口冲突')
        if '采集效率' in d:
            out['效率']=fields(group(d,'采集效率'),'新增尝试数 新增证据数 有效推进组数 停滞组数 受限待核数','基线可比')
    elif kind.startswith('cycle '):
        require(d,'状态 动作 未入索引数 未决传输数 阻塞原因 允许上传 允许直接写表 允许采集 允许自动验收 允许提交 总表已更改')
        if not isinstance(d['明细'],list):alerts.add('列表结构异常')
        if d.get('允许上传') is not False or d.get('允许采集') is not False:alerts.add('调度与原许可标志冲突')
        out['状态']=enum(d.get('状态'),_briefing_cycle)
        action=enum(d.get('动作'),('归档','采集','暂停对账','待复验','核对原票','收尾'))
        if kind=='cycle report':
            out['下轮预览动作']=action
            out['口径']='下轮空额度预览，未授权'
            if d.get('口径')!='按下轮空额度预览，未授予执行权' or '有效余秒' in d:alerts.add('预览口径待核')
        else:
            out['原调度动作']=action
            require(d,'有效余秒')
        if type(d.get('有效余秒')) is int and d['有效余秒']<=120:alerts.add('仅余收尾窗口，禁止开启新业务')
        out.update(fields(d,'历史缺证数 未入索引数 未决传输数 已复验数 本批隔离数 待复验数 未结数 批准数 实物净变化 索引净变化 新件已复验 有效余秒',
                          lists='阻塞原因 下批待批准 预筛隔离'))
        if '单件计划' in d:
            plan=group(d,'单件计划')
            require(plan,'状态 允许上传 允许直接写表')
            out['单件状态']=enum(plan.get('状态'),('待申请单件许可','先对账，禁止重传','已有同版索引，先复用并核对实物',
                                      '非缺失主件，保留原处置并转核验','指定主件已在册且独立回读一致'))
            if action=='核对原票' and not plan.get('原运行号'):alerts.add('原票不明，禁止重发')
        if action in ('暂停对账','待复验','核对原票'):alerts.add('先核原票及回执，禁止重发')
        if action=='采集':alerts.add('调度不等于栏目许可')
        if action=='归档':alerts.add('调度不等于单件许可')
    if kind!='未识别':
        if '当前指令' in d:
            order=group(d,'当前指令')
            out['当前指令']=enum(order.get('结果',order.get('动作')),_briefing_orders)
            if out['当前指令']=='暂停采集':alerts.add('有暂停指令')
        if '本轮调度' in d:
            w=group(d,'本轮调度')
            require(w,'有效期内 指令余秒 待核原票 有本轮动作 允许新增归档候选 仅限核准清单 检索调度')
            window=fields(w,'指令余秒 本轮已发 单轮归档 本轮已查 单轮检索 累计已查 总尝试 新件已用 新件上限',
                          '有效期内 待核原票 有本轮动作','新增缺证排除组')
            window['状态']=enum(w.get('状态'),_briefing_windows)
            search=group(w,'检索调度')
            window.update(fields(search,'等待数 需人工数 受限待核数'))
            if '状态' in search:
                window['检索状态']=enum(search['状态'],('可续查','本轮达到上限','等待退避','需人工复核','本轮无可执行检索'))
            if kind=='cycle next' and out.get('原调度动作') in ('归档','采集'):
                if w.get('有本轮动作') is not True or (out['原调度动作']=='归档' and w.get('允许新增归档候选') is not True):
                    alerts.add('调度与窗口冲突')
            out['调度']=window
            if window['状态']=='仅限对账，本轮无未结原票':alerts.add('仅核原票，禁止开启新业务')
            if w.get('有效期内') is not True:alerts.add('指令未确认有效，禁止开启新业务')
            if w.get('仅限核准清单') is not True:alerts.add('清单限制不明')
            if window.get('指令余秒',0) is not None and window.get('指令余秒',0)<=120:alerts.add('指令不足新操作窗口')
        if '资料入库' in d:
            depot=group(d,'资料入库')
            out['入库']=fields(depot,'新增总表行 新增原件登记行 新增异常行 新增续期行 实时实物数 需查重新件数 未批准公开数 上次未入索引数 上次上传恢复数',
                                lists='待处理')
            if depot.get('待处理'):alerts.add('入库有待处理项')
    if kind!='preflight' and 'status' in d:alerts.add('另有状态待核')
    if kind in ('order show','shelf inspect','checkup','preflight') and '状态' in d:alerts.add('另有状态待核')
    uncertain=('未识别','冲突','错误','缺失','矛盾','不明','有阻塞','结构异常','类型异常','时间异常','有异常状态','另有状态待核')
    if kind=='未识别' or any(any(word in item for word in uncertain) for item in alerts):
        alerts.add('状态不明或存在冲突，禁止开启新业务')
    if alerts:out['须核']=sorted(alerts)
    return out


def _briefing_measure(d,size):
    """Include the counter itself. A decimal boundary can change the length of the difference."""
    import json
    out=_briefing_project(d)
    counts=out['字符']=dict(输入=size,输出=0,减少=0)
    # A one-character change of wording breaks a possible n ↔ n+1 digit-boundary cycle.
    boundary=out['边界']
    for prefix in ('','此','本地'):
        out['边界']=prefix+boundary
        for _ in range(6):
            length=len(json.dumps(out,ensure_ascii=False,separators=(',',':')))
            if counts['输出']==length:return out
            counts['输出']=length
            counts['减少']=size-length
    raise ValueError('无法核实摘要长度，请保留原输出')


def _briefing_selftest():
    import json
    secret='synthetic-private-field'
    source=dict(skill='low-altitude-policy',status='offline',local='1.0.0',active_version='1.0.0',selftest='passed',
                target=secret,instructions_path=secret,instructions=secret*120)
    raw=json.dumps(source,ensure_ascii=False,indent=2)
    summary=_briefing_measure(source,len(raw))
    encoded=json.dumps(summary,ensure_ascii=False,separators=(',',':'))
    blocked=_briefing_project(dict(状态=secret,跳过试点=True,允许开工=False,在途记录号=secret,
                                   明细=[dict(error=secret,允许上传=True)],允许上传=False))
    if (secret in encoded+str(blocked) or len(encoded)!=summary['字符']['输出'] or len(encoded)>=len(raw)
        or '远端未核实' not in summary['须核'] or blocked['原标志']['允许上传'] is not False
        or not {'写入在途','跳过试点，禁止开启新业务','主项与子项标志冲突','原输出含错误或异常'}<=set(blocked['须核'])):
        raise ValueError('摘要离线自检失败')
    return dict(离线通过=True,虚构演练=True,示例字符=summary['字符'],说明='仅核对脱敏与字符差，未测实际 Token，不代替原凭证，不授予上传或写表许可')


def _briefing_run(a):
    if a.action=='selftest':
        if a.input is not None:raise ValueError('自检仅使用内置虚构数据')
        return _briefing_selftest()
    return _briefing_measure(*_briefing_read(a.input))
