"""Local, explainable presales triage for an as-of trace. Bundled into batch.py."""

# Patterns identify questions to investigate, never a product specification or a supplier fit.
_priority_capabilities = (
    ('机巢', r'机巢|(?:无人机|低空)(?:自动)?机库|(?:无人值守|自动化?)机场|无人机基站',
     '核机型、点位供电与回传条件，逐站确认自动起降和补能要求'),
    ('政务调度', r'一网统飞|综合飞一次|统一调度|指挥调度|统飞平台|飞行工单|政务统飞',
     '核跨部门工单、调度权限和存量平台，梳理派单至处置闭环'),
    ('通信感知', r'通感(?:一体|融合)|低空(?:智联网|通信|专网|感知|监视)|公专融合|'
               r'(?<![a-z0-9])(?:5g[- ‐‑–—]?a|1\.4\s*ghz|remote[ -]?id)(?![a-z0-9])',
     '核覆盖高度、盲区和既有站址，列出链路与感知数据的验收指标'),
    ('飞行服务', r'飞行服务|飞行计划申报|空域管理|航路规划|航线审批|飞行保障',
     '核计划申报、空域协同和动态告警流程，确认数据接口责任方'),
    ('AI识别', r'(?<![a-z0-9])ai\s*(?:识别|巡检|算法|分析|检测)|智能识别|算法识别|目标检测|图像识别',
     '核目标类别、样本授权和误报上限，准备同场景算法验证清单'),
    ('巡检服务', r'巡检|巡查|巡护|巡逻|航测',
     '核航线、作业频次与覆盖范围，区分购买服务和设备购置'),
    ('运维', r'运维|运行维护|维保|维护保养|驻场保障',
     '核已有设备、维保边界、合同到期日和响应时限，另查续签情况'),
    ('异构接入', r'多品牌接入|异构接入|存量接入|统一接入|协议适配',
     '核存量品牌和接口授权，逐型号验证遥测、视频和控制能力'),
    ('起降设施', r'起降场|起降点|起降平台|垂直起降设施',
     '核场址、使用机型和建设边界，区分土建与智能化配套'),
)
_priority_domain = (r'低空(?!调)|无人机(?!房|械)|无人驾驶航空器|通用航空|机巢|无人值守机场|'
                    r'一网统飞|综合飞一次|(?<![a-z0-9])(?:evtol|uav)(?![a-z0-9])')
_priority_negative = (r'不(?:含|涉及|包括|包含|采购|购买|新建|建设|新增|纳入|需要|属于|在本|在采购|再|提供|考虑|要求|具备)|'
                      r'无(?:需|关)|取消|排除|禁止|不得|除外|另行采购|仅供参考|暂缓|暂不|非本次|未涉及|未纳入|'
                      r'非低空|非无人机|不作为|不属本|不在范围|不在此次|不在此项')


def _priority_matches(node):
    """Match only the current item. Explicit exclusions override affirmative names."""
    import unicodedata
    hits, blocked = {}, set()
    domain, excluded = False, False
    for key in ('原文短摘', '信号原文', '标题', '项目名称'):
        raw = unicodedata.normalize('NFKC', node.get(key) or '')
        for clause in re.split(r'[。;,！!？?\n]|但是|但(?:仅|本次)|仅(?:采购|购买|提供)', raw):
            negative = re.search(_priority_negative, clause)
            if re.search(_priority_domain, clause, re.I):
                if not negative:
                    domain = True
                elif re.search(r'不涉及(?:任何)?(?:低空|无人机)|非低空|(?:低空|无人机)(?:业务|领域|项目)?无关', clause):
                    excluded = True
            for name, pattern, _ in _priority_capabilities:
                hit = re.search(pattern, clause, re.I)
                if hit:
                    if negative:
                        blocked.add(name)
                    else:
                        hits.setdefault(name, (key, hit.group()))
    return {name: hits[name] for name, _, _ in _priority_capabilities
            if domain and not excluded and name in hits and name not in blocked}


def _priority_rate(row, day):
    """Rank the checks a presales team should do. No participation decision or writeback."""
    from datetime import timedelta
    stage, status = row['阶段'], row['状态']
    published, reviewed = _tender_date(row), _tender_date(row, '核验日')
    fresh = bool(reviewed and 0 <= (day - reviewed).days <= 7)
    due = _tender_date(row, '截止日') if stage == '招标' else None
    left = (due - day).days if due else None
    matches = _priority_matches(row)
    issues = list(row.get('问题') or [])
    if row.get('已核') is not True:
        issues.append('本件证据待核')
    if row.get('金额待核') is True or '金额待核' in row.get('穿透状态', ''):
        issues.append('金额口径或变动待核')
    if not published or published > day:
        issues.append('事实日期缺失或晚于基准日')
    elif not reviewed or not published <= reviewed <= day:
        issues.append('核验日期缺失或与事实日期、基准日冲突')
    if stage not in ('政策', '计划', '线索', '资金', '预算', *_tender_types):
        issues.append('阶段待核')
    if stage in ('资金', '预算', *_tender_types):
        if not all(present(row.get(k)) for k in ('项目名称', '采购人', '实施地区', '年度', '业务编号')):
            issues.append('核项目、采购人、实施地区、年度和业务编号')
    stopped = status in {'已' + x for x in _tender_stop}
    if stage in _tender_types:
        action = row.get('动作') or '原始'
        invalid_stop = (action in _tender_stop or stopped) and status != '已' + action
        if action not in ('原始', *_tender_edit, *_tender_stop) or invalid_stop:
            issues.append('采购动作与当前状态不符')
        if stage in ('招标', '意向') and not stopped:
            if re.search('废标公告|流标公告|撤销公告|中止公告|暂停公告|终止公告|中标公告|成交公告|中标结果公告',
                         row.get('标题', '')):
                issues.append('标题疑有变动或结果，核公告阶段和轮次')
        if (not present(row.get('标包')) or row.get('标包') in _tender_unclear_lot
                or stage != '意向' and row.get('标包') == '项目整体'
                or not re.fullmatch('[1-9][0-9]{0,8}', row.get('轮次', ''))):
            issues.append('采购标包或轮次待核')
        if status in ('待核', '截止日待核', '截止时刻待核', '采购渠道待核'):
            issues.append(status)
        elif not stopped and published:
            expected = {'意向': '意向跟踪', '结果': '结果已公告', '合同': '合同跟踪'}
            if stage == '招标':
                expected[stage], _ = _tender_decision(dict(row, 类型=stage, 动作='原始'), day, [])
            if status != expected[stage]:
                issues.append('采购状态与当前事实不符')
            if stage in ('结果', '合同') and not present(row.get('供应商')):
                issues.append('成交或签约主体待核')
    elif status == '待核':
        issues.append('状态待核')
    if (stage in ('资金', '预算') and row.get('动作') != '原始'
            and not (stage == '预算' and row.get('动作') == '调整')):
        issues.append('财政变动待核')

    scored, reasons = {}, []
    issues = list(dict.fromkeys(issues))
    if issues:
        band, delay = '待核', 0
        reasons.append('资料或状态存在疑点，暂缓排序')
        todo = '核对' + '、'.join(issues) + '，查原件及后续变动后复算'
    elif stopped:
        band, delay = '关闭', None
        reasons.append('本轮' + status)
        todo = '留存本轮依据，有恢复或重招公告时另核新轮'
    elif stage in ('结果', '合同'):
        band, delay = '存量', 30
        reasons.append('已到' + stage + '阶段，只跟踪履约和后续采购')
        todo = '查结果更正、合同和履约范围' if stage == '结果' else '核服务到期日与续签记录，另查后续采购'
    elif stage == '招标' and left < 0:
        band, delay = '关闭', 1
        reasons.append('已过公示截止日，原窗口关闭，结果待查')
        todo = '查最新更正、结果、终止或重招公告'
    elif stage in ('政策', '计划', '线索'):
        band, delay = '观察', 30
        reasons.append(stage + '层面信号，尚需核实采购安排')
        todo = '追责任单位、年度实施清单、项目预算和地方配套'
    elif not matches:
        band, delay = '观察', 30
        reasons.append('本件未识别到明确低空业务方向')
        todo = '回查本标包需求书、服务范围与排除条款'
    else:
        # Distinct signals only. Repeated words, larger amounts and multiple policy levels add no points.
        scored = {
            '推进阶段': {'招标': 25, '意向': 20, '预算': 15, '资金': 10}[stage],
            '近期核验': 10 if fresh else 0,
            '需求线索': 20,
            '预算依据': 15 if row.get('预算有据') is True else 0,
            '政策依据': 10 if row.get('政策有据') is True else 0,
            '窗口紧迫': 0 if left is None else (20 if left <= 14 else 5),
        }
        reasons.append(stage + '阶段')
        if scored['预算依据']:
            reasons.append('预算有据')
        if scored['政策依据']:
            reasons.append('政策有据')
        if stage == '招标':
            band, delay = ('P0', 0) if fresh and left <= 14 and scored['预算依据'] else ('P1', min(1, left - 1))
            reasons += ['距公告截止日' + str(left) + '天', '参与资格和递交条件仍须复核']
            if fresh:
                reasons.append('本件7天内核验')
            if left > 14:
                reasons.append('尚在14天紧急复核窗口之外')
            if not scored['预算依据']:
                reasons.append('未核到预算依据，最高P1')
            todo = '核最新更正、资格、获取文件期限和递交条件'
        elif stage == '意向':
            band, delay = 'P1', 7
            reasons.append('尚待正式采购公告')
            todo = '跟踪正式采购公告、标包和采购编号'
        else:
            band, delay = 'P2', 14
            reasons.append('财政依据仅支持前期跟踪')
            todo = '核项目支出绩效目标、预算安排与采购意向'
        if not fresh:
            reasons.append('本件核验超过7天，先查后续公告')
            todo = '先查核验日后有无变动，再' + todo
        todo += '。' + '。'.join(advice for name, _, advice in _priority_capabilities if name in matches)
    reasons.extend(name + '（' + key + '命中“' + term + '”）' for name, (key, term) in matches.items())
    follow = (day + timedelta(days=delay)).isoformat() if delay is not None and delay <= (date.max-day).days else ''
    return dict(领域=list(matches), 评分=sum(scored.values()), 优先级=band, 评分明细=scored,
                评级依据=reasons, 下一步=todo, 跟进日=follow, 拦截原因=issues)
