"""依据指定日期和本地证据分流项目。不联网，不代替负责人复核。"""
import argparse
import csv
import hashlib
import json
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

if Path(__file__).name == "batch.py":
    op_batch = sys.modules[__name__]
else:
    import importlib.util
    op_spec = importlib.util.spec_from_file_location("op_batch", Path(__file__).with_name("batch.py"))
    op_batch = importlib.util.module_from_spec(op_spec)
    op_spec.loader.exec_module(op_batch)

OP_RULES = {
    '版本': 'opportunity-1',
    '关注时窗天': 90,
    '时效复核天': 7,
    '权重': {'场景适配': 30, '推进证据': 25, '时间紧迫': 20, '主体明确': 15, '进入条件': 10},
    '产品词': {
        '多品牌接入': ['多品牌', '存量接入', '异构接入', '统一接入', '协议适配'],
        '自动机场': ['机巢', '机库', '自动机场', '无人值守机场', '无人机基站'],
        '智能巡检': ['AI识别', '智能巡检', '算法识别', '机载智能', '边缘计算', 'AI巡检'],
        '指挥调度': ['一网统飞', '综合飞一次', '统一调度', '统飞平台', '飞行工单', '指挥调度'],
        '低空通信': ['公专融合', '1.4GHz', '1.4G专网', '5G-A', '通感一体', '通感融合']
    },
    '信号词': {
        '合作与申报':['奖补','申报','专项资金','补贴','合作单位'],
        '运维与续采':['运维','续采','续约','维保'],
        '存量整合':['跨部门','资源整合','多品牌','存量','统一调度','统飞','综合飞一次','共建共享'],
        '区县推广':['区县','各县','县域','各区','推广','复制应用','试点扩面'],
        '新增建设':['新建','建设','立项','扩建','部署','新增','投资计划']
    },
    '排除词': [],
}
OP_NAMES = {
    '政策': '政策 规划 行动方案 政策方向 鼓励',
    '建设': '年度任务 年度计划 计划投资 投资计划 立项 立项批复 可研批复 重点项目 建设计划 预算 预算安排 项目储备',
    '意向': '意向 采购意向 采购意向公告 需求公示 需求调查 采购需求调查 征求意见',
    '公告': '公告 招标 采购 招标公告 公开招标公告 采购公告 竞争性磋商公告 询价公告',
    '变更': '变更 补充 更正 更正公告 变更公告 延期 延期公告 恢复 恢复公告',
    '暂停': '暂停 中止 暂停公告 中止公告 暂缓',
    '结果待查': '候选公示 评标公示 中标候选人公示 开标 评标 预中标',
    '成交': '成交 中标 已成交 已中标 定标 结果公示 中标结果 中标公告 成交公告 中标结果公告 成交结果公告 中标（成交）结果公告',
    '合同': '合同 合同公告 合同签订 签约 履约 验收 履约验收',
    '关闭': '终止 已终止 终止公告 取消 已取消 撤销 已撤销 作废 废标 废标公告 流标 已撤回 失效',
    '申报': '申报 申报指南 申报通知 组织申报 奖补申报',
    '资金': '资金 专项资金 奖补 支持政策 资金安排',
    '兑现': '公示 结果 下达 拨付 兑现 已兑现 资金下达 奖补公示 名单公示',
}
OP_STAGE = {word: k for k, words in OP_NAMES.items() for word in (words+' '+k).split()}
OP_ACTIVE = {'投标评估', '申报评估', '采购跟踪', '前期研判', '续采复查'}
OP_NEXT = {
    '投标评估': '复看最新更正、获取文件时限和资格，提交人工投标决策。',
    '申报评估': '核查适用主体、费用期间、报送方式和地方截止日。',
    '采购跟踪': '订阅正式采购公告、更正和结果，核对预算来源。',
    '前期研判': '核建设主体、既有资产、预算及建设方式，形成访谈问题。',
    '续采复查': '查续签、延期及新一轮采购，只做存量复查。',
    '地区观察': '追年度分解、责任单位和地方实施安排。',
    '申报观察': '追申报指南、适用对象与本地报送期限。',
    '存量跟踪': '查合同、履约范围及可复查的服务起止日。',
    '结果待查': '查结果公告及最新更正，不作当前可投标段。',
    '已关闭': '保留本轮历史。新一轮须另有采购或申报依据。',
    '排除': '保留反证和排除原因，有新证据再复核。',
    '补查': '按待核事项补证并重新扫描，不向业务端发机会提醒。'
}

def op_assert(ok, msg):
    if not ok:
        raise ValueError(msg)

def op_string(x):
    if isinstance(x, str) and op_batch.present(x):
        return x.strip()
    return str(x) if type(x) in (int,float) else ''

def op_val(o, *keys):
    return next((op_string(o.get(k)) for k in keys if op_string(o.get(k))), '')

def op_day(x):
    try:
        return op_batch.iso(x)
    except ValueError:
        return None

def op_hash(obj):
    body = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return hashlib.sha256(body.encode()).hexdigest()

def op_rules(custom):
    if not custom:
        return OP_RULES
    settings = op_batch.read(custom)
    op_assert(isinstance(settings, dict) and settings.keys() == OP_RULES.keys()
              and settings['版本'] == OP_RULES['版本'], '规则字段或版本错误，请从 rules 重新导出')
    weights = settings['权重']
    op_assert(isinstance(weights, dict) and weights.keys() == OP_RULES['权重'].keys()
              and all(type(i) is int and 0 <= i <= 100 for i in weights.values())
              and sum(weights.values()) == 100, '五项权重须为非负整数且合计 100')
    for k, limit in [('关注时窗天', 365), ('时效复核天', 30)]:
        op_assert(type(settings[k]) is int and 1 <= settings[k] <= limit, k+'须在 1 至 '+str(limit)+' 之间')
    groups = settings['产品词']
    op_assert(isinstance(groups, dict) and 0 < len(groups) <= 50
              and all(1 <= len(k.strip()) <= 40 and groups[k] for k in groups), '产品词应含有效分类')
    signals = settings['信号词']
    op_assert(isinstance(signals, dict) and signals.keys() == OP_RULES['信号词'].keys(),
              '信号词须保留五个预设类别')
    for terms in [*groups.values(), *signals.values(), settings['排除词']]:
        op_assert(isinstance(terms, list) and len(terms) <= 100 and all(
            isinstance(t, str) and 0 < len(t.strip()) <= 40 for t in terms), '词表仅允许短文本数组')
    return settings

def op_index(data, key):
    pk = op_batch.FIELDS[key].split()[0]
    rows = data.get(key, [])
    op_assert(isinstance(rows, list), key+'必须为数组')
    out = {}
    for row in rows:
        op_assert(isinstance(row, dict) and op_val(row, pk), key+'缺少唯一编号')
        ident = op_val(row, pk)
        op_assert(ident not in out, key+'编号重复，请核对来源')
        out[ident] = row
    return out

def op_read(source):
    """CSV 是 audit --export 生成的原样分表，证据仍在批次根。"""
    if source.is_dir() and (source/'results.json').is_file():
        source = source/'results.json'
    if source.is_file():
        op_assert(source.suffix.lower() == '.json', '请选择批次目录、JSON 或原批次下的导出目录')
        data = op_batch.read(source)
        op_assert(isinstance(data, dict), '输入应为 JSON 对象')
        root = source.parent
    else:
        root, data = source.parent, {}
        for i, name in enumerate(op_batch.FIELDS, 1):
            if name not in ('文件版本','条款','附件','项目事件','资金批次'):
                continue
            file = source/f'{i:02}_{name}.csv'
            if not file.exists():
                continue
            with file.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream, strict=True)
                keys = reader.fieldnames or []
                op_assert(keys and len(keys) == len(set(keys)), '分表表头为空或重复')
                data[name] = []
                for row in reader:
                    op_assert(None not in row and None not in row.values(), '分表行列不一致')
                    for k in ('大小','应取附件数'):
                        if k in row:
                            row[k] = int(row[k]) if row[k].isdigit() else None
                    for k in OP_FLAGS:
                        if row.get(k) in ('True','False','true','false'):
                            row[k] = row[k].lower() == 'true'
                    data[name].append(row)
    op_assert(any(k in data for k in ('项目事件','资金批次','条款')), '未找到可识别的原批次数据')
    return root, data

OP_FLAGS = ('原文已核','主体已核','范围已核','主体官网已核','资格符合','适配已核','续签已排查')

def op_link(raw):
    try:
        u = urlsplit(raw)
        if not op_batch.validurl(raw) or not re.fullmatch('[a-zA-Z0-9.-]+', u.hostname) or u.password is not None:
            return '', False
        if re.search(r'(?i)token|auth|secret|session|signature|cookie|password|credential|ticket|key=', raw):
            return '', False
        return raw, u.hostname.endswith('.gov.cn') or u.hostname == 'gov.cn'
    except (ValueError, TypeError):
        return '', False

def op_doc(root, doc, att):
    bad = []
    url, gov = op_link(doc.get('原文链接'))
    if not url or (not gov and doc.get('主体官网已核') is not True):
        bad.append('核实来源机构及公开网址')
    if not op_val(doc, '原件定位') or doc.get('正文') != '完整':
        bad.append('补原件定位或完整正文')
    if doc.get('状态') not in ('现行有效','部分修改','历史'):
        bad.append('核文件状态、效力与适用时段')
    if doc.get('状态') == '部分修改' and not op_val(doc, '效力依据'):
        bad.append('核修改范围')
    def check(row, key, kind):
        rel = op_val(row, key)
        if not rel.replace(chr(92), '/').startswith('evidence/'):
            return ['缺 evidence 下原件']
        return op_batch.evidence_issues(root, row, kind)
    bad.extend(check(doc, '原件路径', '文件版本'))
    expected = doc.get('应取附件数')
    if type(expected) is not int or expected != len(att):
        bad.append('核对应取附件数')
    for row in att:
        if row.get('状态') != '已核' or not op_link(row.get('链接'))[0]:
            bad.append('附件未核或缺来源')
        bad.extend(check(row, '路径', '附件'))
    return bad, url

def op_events(root, data, day):
    versions = op_index(data, '文件版本')
    clauses = op_index(data, '条款')
    attach = op_index(data, '附件')
    projects = op_index(data, '项目事件')
    funds = op_index(data, '资金批次')
    by_version, checked = defaultdict(list), {}
    for a in attach.values():
        by_version[op_val(a, '版本号')].append(a)
    emitted, future = [], []
    source_rows = [('项目', key, row) for key, row in projects.items()]
    source_rows += [('资金', key, row) for key, row in funds.items()]
    linked = {op_val(row, '条款号') for _, _, row in source_rows}
    for key, cl in clauses.items():
        if key not in linked and re.search('低空|无人机|统飞|机巢|政务飞行|通航|自动机场|航空器', op_val(cl,'原文短摘')+op_val(cl,'行为')):
            source_rows.append(('条款', key, {'条款号':key, '阶段':'政策'}))
    for kind, ident, row in source_rows:
        issues = []
        cid = op_val(row, '条款号')
        cl = clauses.get(cid, {})
        vid = op_val(cl, '版本号')
        doc = versions.get(vid, {})
        aid = op_val(cl,'附件号')
        att = attach.get(aid, {})
        publication = op_val(doc,'公布','网页发布')
        raw = op_val(row, '日期') or publication
        event_day, published = op_day(raw), op_day(publication)
        if (event_day and event_day > day) or (published and published > day):
            future.append(kind+'-'+ident)
            continue
        if not event_day or (kind == '项目' and not op_day(row.get('日期'))):
            issues.append('核事件日期')
        if not published:
            issues.append('核原件公开日期')
        if not cl or not doc:
            issues.append('补条款与版本关联')
        if not op_val(cl, '位置') or not op_val(cl,'原文短摘'):
            issues.append('补条款位置与原文短摘')
        if aid and (not att or op_val(att,'版本号') != vid):
            issues.append('条款关联的附件不属于该版本')
        if vid not in checked:
            checked[vid] = op_doc(root, doc, by_version[vid])
        problems, url = checked[vid]
        if url and urlsplit(url).hostname.endswith('.invalid') and data.get('虚构示例') is not True:
            issues.append('测试地址不能证明真实事件')
        issues.extend(problems)
        state = op_val(row,'阶段')
        stage = OP_STAGE.get(state,'未知')
        if kind == '资金' and stage not in ('资金','兑现','申报','变更','暂停','关闭'):
            stage = '未知'
        if stage == '未知' or (kind == '项目' and stage in ('资金','申报','兑现')):
            issues.append('核实事件阶段')
        is_fund = kind == '资金'
        project = op_val(row,'项目号') if not is_fund else op_val(row,'批次号')
        lot = op_val(row,'标包') if not is_fund else op_val(row,'对象')
        rnd = op_val(row,'轮次') if not is_fund else op_val(row,'批次')
        if kind == '条款':
            project, lot, rnd = vid, cid, '观察'
        if not (project and lot and rnd):
            issues.append('补齐批次号、对象、批次' if is_fund else '补齐项目号、标包和轮次')
        issuer = op_val(doc,'发文地区','地区')
        area = issuer if kind == '条款' else op_val(row,'适用地区' if is_fund else '实施地区')
        if not area:
            issues.append('核实施或适用地区')
        actor = op_val(row,'采购人','责任单位','主管机关') or (op_val(doc,'制发机关') if is_fund else '')
        label = op_val(row,'项目名称','批次') or op_val(doc,'标题')
        check_date = op_day(row.get('核验日'))
        if kind != '条款':
            if any(k in row and row[k] not in (None,'') and type(row[k]) is not bool for k in OP_FLAGS):
                issues.append('核验标记应为布尔值')
            if not (row.get('原文已核') is True and op_val(row,'复核人') and check_date
                    and event_day and published and max(event_day,published) <= check_date <= day):
                issues.append('核原文、复核人及核验日')
            if not actor or row.get('主体已核') is not True:
                issues.append('核采购或实施主体')
            if not label or row.get('范围已核') is not True:
                issues.append('核标段或资金范围')
        doc_status = op_val(doc,'状态')
        if doc_status == '历史' and stage not in ('关闭','成交','合同','兑现','政策'):
            issues.append('历史依据不能证明当前窗口')
        for field in ('施行','届满'):
            d = op_val(doc,field)
            if d and (not op_day(d) or (op_day(d) > day if field == '施行' else op_day(d) < day)):
                issues.append('复核原文施行与届满边界')
        source = dict(事件号=ident,来源表=kind,阶段=state,日期=raw,版本号=vid,条款号=cid,
                      发文地区=issuer,公开日=publication,条款短摘=op_val(cl,'原文短摘')[:300],采购编号=op_val(row,'采购编号'),
                      核验日=op_val(row,'核验日'),更正对象=op_val(row,'更正对象'),
                      更正后阶段=op_val(row,'更正后阶段'),主体=actor,
                      标题=op_val(doc,'标题'),原文链接=url,原件定位=op_val(doc,'原件定位'),
                      附件号=aid,附件定位=op_val(att,'定位'),位置=op_val(cl,'位置'),
                      摘要值=op_val(att if aid else doc,'摘要值'),待核=list(dict.fromkeys(issues)))
        # 只展示原报数值与单位，既不折算，也不从母项目向标包分摊金额。
        if op_val(row,'金额'):
            source.update(金额=op_val(row,'金额'),单位=op_val(row,'单位'),
                          金额性质=op_val(row,'金额性质') or ('资金口径待核' if is_fund else '项目口径待核'))
        key = (kind, project or '待核-'+ident, lot, rnd)
        event = dict(key=key,stage=stage,check=check_date,when=event_day,source=source,
                     label=label,actor=actor,area=area,row=row,project=project,lot=lot,rnd=rnd,
                     text=' '.join([label, op_val(cl,'原文短摘'), op_val(cl,'行为')]).casefold())
        emitted.append(event)
    return emitted, future

OP_FINAL = {'成交','合同','关闭','兑现'}
OP_NO_BID = ('单一来源','直接采购','内部采购','协议供货','定点采购','非公开招标')
OP_OPEN = ('公开招标','竞争性磋商','竞争性谈判','询价','公开询价','公开比选','公开遴选')

def op_sort(e):
    return (e['when'] or date.min, e['stage'] in OP_FINAL, e['stage'] == '合同',
            e['stage'] == '变更', e['source']['事件号'])

def op_hits(text, terms):
    return [term for term in terms if term.strip().casefold() in text]

def op_queue(e, day, settings, reasons, problems):
    row, kind, stage = e['row'], e['key'][0], e['stage']
    window = settings['关注时窗天']
    if stage == '变更':
        stage = OP_STAGE.get(op_val(row,'更正后阶段'),'未知')
        if stage not in ({'申报','资金','兑现','关闭','暂停'} if kind == '资金'
                         else {'公告','意向','建设','关闭','暂停','成交','合同','结果待查'}):
            problems.append('核实更正后的完整状态')
    due_field = {'公告':'截止日','申报':'截止日','意向':'预计采购日','合同':'合同截止'}.get(stage)
    raw_due = op_val(row,due_field) if due_field else ''
    if stage == '申报':
        raw_due = op_val(row,'地方截止','截止日')
    due = op_day(raw_due)
    days = (due-day).days if due else None
    if raw_due and not due:
        problems.append('核对期限的日历日期')
    if kind == '资金' and stage not in ('资金','申报','兑现','暂停','关闭'):
        problems.append('资金记录不得作为采购公告')
    if stage in ('兑现','关闭'):
        reasons.append('该轮已结束')
        return '已关闭', raw_due
    if stage in ('成交','合同'):
        reasons.append('本标段已有成交或履约证据')
        start = op_day(row.get('合同开始'))
        if stage == '合同' and days is not None and 0 <= days <= window:
            if start and start <= day and start < due and row.get('续签已排查') is True:
                reasons.append('合同有确切起止日且已核续签情况')
                return '续采复查', raw_due
            problems.append('补合同起止及续签、延期、新成交排查证据')
        return '存量跟踪', raw_due
    if stage == '暂停':
        problems.append('暂停期间不得投标或申报，追恢复或终止通知')
        return '补查', raw_due
    if stage == '结果待查':
        reasons.append('已过公告阶段')
        return '结果待查', raw_due
    if row.get('资格符合') is False:
        reasons.append('明确不符合参与条件')
        return '排除', raw_due
    if stage in ('公告','申报'):
        if not days:
            problems.append('核对当日具体截止时刻' if days == 0 else '核最新截止日')
        elif days < 0:
            reasons.append('已过公示的截止日')
            return ('结果待查' if stage == '公告' else '已关闭'), raw_due
        if stage == '公告':
            method = op_val(row,'采购方式')
            if any(x in method for x in OP_NO_BID):
                reasons.append('本轮不开放一般竞争')
                return '排除', raw_due
            if method not in OP_OPEN:
                problems.append('核采购方式及进入渠道')
        if row.get('资格符合') is not True:
            problems.append('核准参与资格及限制条件')
        return ('投标评估' if stage == '公告' else '申报评估'), raw_due
    if stage == '意向':
        if days is not None and days < 0:
            problems.append('预计采购日期已过，追新公告')
        reasons.append('采购意向不等于正式招标')
        return '采购跟踪', raw_due
    if stage == '资金':
        return '申报观察', raw_due
    if stage == '建设':
        return '前期研判', raw_due
    return '地区观察', raw_due

def op_signal(text, queue, kind, cfg):
    """仅列调查方向，单个词不能证明已发生建设或续采。"""
    reasons = {}
    for name in OP_RULES['信号词']:
        if kind == '资金' and name == '新增建设':
            continue
        words = op_hits(text,cfg['信号词'][name])
        if kind == '资金' and name == '合作与申报':
            words.append('资金批次记录')
        if queue in ('存量跟踪','续采复查') and name == '运维与续采':
            words.append('已有成交或合同记录')
        if words:
            reasons[name] = words
    return reasons

def op_score(e, queue, raw_due, day, cfg, products):
    row = e['row']
    due = op_day(raw_due)
    gap = (due-day).days if due else None
    grades = {
        '场景适配': 2 if row.get('适配已核') is True else int(bool(products) and row.get('适配已核') is not False),
        '推进证据': 1 if queue == '前期研判' else 2,
        '时间紧迫': (0 if gap is None or gap < 0 or gap > cfg['关注时窗天'] else (2 if gap <= 14 else 1)),
        '主体明确': 2 if e['actor'] and row.get('主体已核') is True else 0,
        '进入条件': 2 if row.get('资格符合') is True else 0
    }
    return {k: cfg['权重'][k] * grade / 2 for k,grade in grades.items()}

def op_card(events, day, cfg, external):
    history = sorted(events, key=op_sort)
    last = history[-1]
    kind = last['key'][0]
    problems, reasons = list(external), []
    colliding = [e for e in history if e['when'] == last['when']]
    if len({e['stage'] for e in colliding}) > 1 and last['stage'] != '变更':
        problems.append('同日出现不同阶段，核实先后顺序')
    if len({op_hash({k:v for k,v in e['row'].items() if k not in ('事件号','记录号','条款号')})
            for e in colliding if e['stage'] == last['stage']}) > 1:
        problems.append('同日同阶段记录不一致，核对更正和转载')
    if len({e['actor'] for e in history if e['actor']}) > 1:
        problems.append('核对同项目同标包的主体差异')
    if len({e['area'] for e in history if e['area']}) > 1:
        problems.append('核对跨地区项目的实施范围')
    if any(not e['when'] or e['stage'] == '未知' for e in history):
        problems.append('核全本轮事件日期与阶段')
    prior = {OP_STAGE.get(e['source']['更正后阶段'],'未知') if e['stage']=='变更' else e['stage']
             for e in history[:-1]}
    if prior & OP_FINAL and last['stage'] not in OP_FINAL:
        problems.append('本轮已有结束记录，核实新轮次或更正范围')
    if '结果待查' in prior and last['stage'] not in OP_FINAL | {'结果待查'}:
        problems.append('核结果阶段后的变更与轮次')
    if '公告' in prior and last['stage'] in ('建设','意向','政策'):
        problems.append('公告阶段倒退，复核本轮事件顺序')
    if last['stage'] == '变更':
        previous = op_val(last['row'],'更正对象')
        if (not previous or len(history) < 2 or previous != history[-2]['source']['事件号']
                or history[-2]['source']['待核']):
            problems.append('更正未明确关联同轮同标段原事件')
    elif '暂停' in prior and last['stage'] not in OP_FINAL:
        problems.append('核暂停后的正式恢复依据')
    problems.extend(last['source']['待核'])
    queue, due = op_queue(last, day, cfg, reasons, problems)
    row = last['row']
    if queue in OP_ACTIVE and (not last['check'] or (day-last['check']).days > cfg['时效复核天']):
        problems.append('复查最近公告、更正、暂停与结果')
    hits = {k:words for k,terms in cfg['产品词'].items() if (words:=op_hits(last['text'],terms))}
    negative = op_hits(last['text'],cfg['排除词'])
    if queue in OP_ACTIVE and row.get('资格符合') is False:
        queue = '排除'
        reasons.append('明确不符合参与条件')
    if queue in OP_ACTIVE and (negative or row.get('适配已核') is False):
        queue = '排除'
        reasons.append('排除词命中或明确不匹配产品')
    relevant = re.search(r'无人机|低空|无人驾驶航空|统飞|机巢|自动机场|通航|通用航空|航空器|综合飞一次|政务飞行|空域|evtol', last['text'])
    if queue in OP_ACTIVE and not relevant and row.get('适配已核') is not True:
        problems.append('未找到低空业务上下文，防止同名词误收')
    signals = op_signal(last['text'],queue,kind,cfg)
    if queue in ('投标评估','申报评估') and re.search(
            '暂停|中止|已撤销|已终止|废标|已成交|已中标|已过期|不再申报|不予受理|结果公告|已取消|单一来源|不再采购',
            last['text']):
        problems.append('摘要包含限制或结束信号，复查阶段和原件范围')
    if queue in OP_ACTIVE and not (hits or signals or row.get('适配已核') is True):
        problems.append('尚无明确产品或业务信号')
    if problems:
        queue = '补查'
    score = op_score(last, queue, due, day, cfg, hits) if queue in OP_ACTIVE else {}
    return dict(线索号='L'+op_hash(last['key'])[:20],来源表=kind,项目号=last['project'],
                标包或对象=last['lot'],轮次或批次=last['rnd'],名称=last['label'],地区=last['area'],
                主体=last['actor'],事件号=last['source']['事件号'],阶段=last['source']['阶段'],
                事件日期=last['source']['日期'],核验日=op_val(row,'核验日'),参考日期=due,
                处理队列=queue,候选信号=list(signals),信号依据=signals,产品命中=hits,排除词=negative,
                同队列评分=sum(score.values()) if score else None,分项=score,判断依据=reasons,
                待核=list(dict.fromkeys(problems)),下一步=OP_NEXT[queue],
                跟进人=op_val(row,'跟进人') or '待分配',复查日=op_val(row,'复查日'),
                证据链=[e['source'] for e in history])

def op_analyze(root, data, day, cfg):
    rows, future = op_events(root, data, day)
    groups, shared = defaultdict(list), defaultdict(set)
    for e in rows:
        groups[e['key']].append(e)
        if e['stage'] in OP_FINAL | {'暂停','变更','结果待查','未知'} and e['project']:
            if not e['lot'] or e['lot'] in ('项目整体','全项目','所有标包','全部','整项') or not e['rnd']:
                shared[e['key'][:2]].add(e['key'])
    latest = defaultdict(dict)
    for key, events in groups.items():
        latest[key[:3]][key[-1]] = max(e['when'] or date.max for e in events)
    cards = []
    for key, events in groups.items():
        external = []
        if shared[key[:2]] - {key}:
            external.append('存在整项或范围不明的变动，核对受影响标包与轮次')
        rounds = latest[key[:3]]
        if any(other != key[-1] and when >= rounds[key[-1]] for other,when in rounds.items()):
            candidate = op_card(events,day,cfg,external)
            if candidate['处理队列'] in OP_ACTIVE:
                external.append('同一标包存在其他新轮次或同日记录，先核旧轮状态')
        card = op_card(events,day,cfg,external)
        cards.append(card)
    rank = {k:i for i,k in enumerate(OP_NEXT)}
    cards.sort(key=lambda c:(rank[c['处理队列']], -(c['同队列评分'] or 0), c['线索号']))
    return dict(基准日=day.isoformat(),范围号=op_val(data,'范围号'),虚构示例=data.get('虚构示例') is True,
                规则摘要=op_hash(cfg),输入摘要=op_hash(data),线索数=len(cards),未来事件=future,
                待研判数=sum(c['处理队列'] in OP_ACTIVE for c in cards),补查数=sum(bool(c['待核']) for c in cards),
                队列计数=dict(Counter(c['处理队列'] for c in cards)),线索=cards,
                说明='仅作离线研判。分数限同队列内排序，不代表成交概率。原报金额只在各事件中展示，不跨口径合计。')

def op_export(report, target):
    op_batch.write(target/'商机研判.json',report)
    top = ['线索号','地区','名称','主体','处理队列','同队列评分','候选信号','产品方向','阶段',
           '参考日期','下一步','待核','判断依据','跟进人','复查日','项目号','标包或对象','轮次或批次']
    gap = ['线索号','地区','名称','待核','下一步','跟进人','复查日']
    common = ['事件号','版本号','条款号','附件号','原文链接','位置','基准日','虚构示例']
    for label, fields in [('商机清单',top),('补查清单',gap)]:
        with (target/(label+'.csv')).open('x',encoding='utf-8-sig',newline='') as f:
            writer = csv.writer(f)
            writer.writerow(fields+common)
            for c in report['线索']:
                if fields is gap and not c['待核']:
                    continue
                row = dict(c['证据链'][-1],**c,产品方向=list(c['产品命中']),
                           基准日=report['基准日'],虚构示例='是' if report['虚构示例'] else '否')
                writer.writerow([op_batch.csvval('、'.join(v) if isinstance(v,list) else v)
                                 for k in fields+common for v in [row.get(k)]])

def op_example(folder):
    data = {'虚构示例': True, '范围号': 'offline-example', '项目事件': [], '资金批次': [], '条款': [], '文件版本': []}
    (folder/'evidence').mkdir(parents=True)
    def add(ident, name, stage, title, when='2030-02-01', lot='包一', pid=None, qty=None, **extra):
        row = dict(条款号='C'+ident, 日期=when, 阶段=stage, 核验日='2030-02-02', 复核人='虚构复核员',
                   主体已核=True, 范围已核=True, 原文已核=True, **extra)
        if stage == '申报':
            row.update(记录号=ident,批次号='F01',批次=name,对象='示例企业',适用地区='示例省/演示市')
            data['资金批次'].append(row)
        else:
            row.update(事件号=ident,项目号=pid or 'P'+ident,标包=lot,轮次='1',项目名称=name,实施地区='示例省/演示市',采购人='示例市演示单位')
            data['项目事件'].append(row)
        if qty:
            row.update(金额=qty, 单位='万元')
        txt = '仅供离线回归的虚构材料。'+name+'。'+stage+'。'+title+'。'+json.dumps(row,ensure_ascii=False)
        rel = 'evidence/'+ident+'.txt'
        (folder/rel).write_bytes(txt.encode())
        data['文件版本'].append(dict(版本号='V'+ident,标题=name+'（虚构）',正文='完整',
            原文链接='https://demo.example.invalid/'+ident,主体官网已核=True,地区='示例省/演示市',
            制发机关='示例市演示单位',状态='现行有效',应取附件数=0,公布=when,原件定位='第1段',
            原件路径=rel,摘要值=hashlib.sha256(txt.encode()).hexdigest(),大小=len(txt.encode())))
        data['条款'].append(dict(条款号='C'+ident,版本号='V'+ident,位置='第1段',原文短摘=title))
    add('01','甲市无人机共用','年度计划','新建自动机场并向区县推广',lot='项目整体',
        qty=2000,金额性质='总投资',适配已核=True)
    add('02','甲市无人机共用','采购公告','机巢采购',lot='云资源',pid='P01',when='2030-01-15',
        采购方式='公开招标',截止日='2030-01-30',资格符合=True)
    add('03','甲市无人机共用','成交','云资源已成交',lot='云资源',pid='P01',qty=38,金额性质='成交价')
    add('04','乙市政务航空','采购意向','多品牌接入与统一调度',适配已核=True)
    add('05','丙市无人机','招标公告','新建机巢',采购方式='公开招标',截止日='2030-02-16',资格符合=True)
    add('06','丁县无人机','招标公告','新建机巢',采购方式='公开招标',截止日='2030-02-01',资格符合=True)
    add('07','戊区无人机','招标公告','新建机巢',采购方式='公开招标',截止日='2030-02-05',资格符合=False)
    add('08','己市无人机','合同','智能巡检运维',合同开始='2030-02-01',合同截止='2030-03-10',续签已排查=True)
    add('09','庚市无人机','招标公告','仅供机巢测试',采购方式='公开招标',截止日='2030-02-22')
    add('10','示例低空奖补第一批','申报','低空通感融合项目申报',地方截止='2030-02-28',资格符合=True)
    op_batch.write(folder/'results.json', data)
    return data

def op_selftest():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        op_example(root)
        _, data = op_read(root)
        def scan():
            r = op_analyze(root, data, date(2030,2,2), OP_RULES)
            return {c['事件号']:c for c in r['线索']}
        cards = scan()
        labels = {'01':'前期研判','03':'存量跟踪','04':'采购跟踪','05':'投标评估',
                  '06':'结果待查','07':'排除','08':'续采复查','09':'补查','10':'申报评估'}
        op_assert({k:c['处理队列'] for k,c in cards.items()} == labels, '队列分流结果不符')
        op_assert(cards['04']['同队列评分'] == 70, '意向评分异常')
        op_assert(len(cards['03']['证据链']) == 2 and len(cards['01']['证据链']) == 1, '标段归并异常')
        op_assert(len(set(s for c in cards.values() for s in c['候选信号'])) == 5, '业务信号异常')
        (root/'evidence/05.txt').write_bytes(b'edited')
        op_assert(scan()['05']['处理队列']=='补查', '摘要变化未被拦截')
        return {'状态':'通过','虚构示例':True,'事件':10,'线索':len(cards),'说明':'未联网、未验证实际项目'}

def op_main():
    p = argparse.ArgumentParser(description='离线商机筛选。事件必须含可追溯的公开依据。')
    p.add_argument('--selftest',action='store_true')
    sub = p.add_subparsers(dest='operation')
    rule = sub.add_parser('rules')
    rule.add_argument('--out',type=Path)
    demo = sub.add_parser('demo')
    demo.add_argument('--out',type=Path,required=True)
    scan = sub.add_parser('scan')
    scan.add_argument('source',type=Path)
    scan.add_argument('--as-of',required=True)
    scan.add_argument('--out',type=Path,required=True)
    scan.add_argument('--rules',type=Path)
    args = p.parse_args()
    try:
        if args.selftest and args.operation is None:
            answer = op_selftest()
        elif args.selftest or args.operation is None:
            p.error('选择 scan、demo、rules 或单独运行 --selftest')
        elif args.operation == 'rules':
            if args.out:
                op_batch.write(args.out, OP_RULES)
                answer = {'规则文件': str(args.out)}
            else:
                answer = OP_RULES
        else:
            if args.operation == 'demo':
                args.out.mkdir(parents=True)
                root, day, cfg = args.out/'示例批次', date(2030,2,2), OP_RULES
                data = op_example(root)
            else:
                day = op_day(args.as_of)
                op_assert(day,'基准日须为 YYYY-MM-DD')
                cfg = op_rules(args.rules)
                root, data = op_read(args.source)
            answer = op_analyze(root, data, day, cfg)
            if args.operation == 'scan':
                args.out.mkdir(parents=True)
            op_export(answer,args.out)
            answer = {k:v for k,v in answer.items() if k != '线索'}
            answer['输出目录'] = str(args.out)
        print(json.dumps(answer, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, csv.Error, RecursionError, OverflowError) as exc:
        p.error(str(exc))

if __name__ == '__main__':
    for op_stream in (sys.stdout, sys.stderr):
        if hasattr(op_stream,'reconfigure'):
            op_stream.reconfigure(encoding='utf-8',errors='replace')
    sys.exit(op_main())
