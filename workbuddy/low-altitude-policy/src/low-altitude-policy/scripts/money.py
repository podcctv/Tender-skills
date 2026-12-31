"""Project-level, as-of monetary facts. Independent stage figures are never a pipeline total."""
_money_roles = {
    '资金': {'资金下达': '资金下达'},
    '预算': {'财政预算': '财政预算', '调整后预算': '财政预算'},
    '意向': {'意向金额': '意向金额'},
    '招标': {'采购预算': '采购预算', '最高限价': '最高限价'},
    '结果': {'中标金额': '成交金额', '成交金额': '成交金额'},
    '合同': {'合同金额': '合同金额'},
}
_money_scale = {'元': 2, '千元': 5, '万元': 6, '百万元': 8, '亿元': 10}
_money_whole = {'项目整体', '未分包'}
_money_stop = {'终止', '撤销', '流标', '废标'}


def _money_fen(value, unit, currency):
    """Parse only exact printed amounts. Rounding, float coercion and currency conversion are not allowed."""
    if currency.upper() not in ('人民币', 'CNY', 'RMB') or unit not in _money_scale:
        raise ValueError('币种或单位不明，未折算')
    if type(value) not in (int, str):
        raise ValueError('金额请用十进制字符串或整数，避免浮点精度损失')
    raw = str(value).strip()
    if len(raw) > 64 or not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?', raw):
        raise ValueError('需要非负单值人民币金额，不能是范围、单价、百分比或增减额')
    whole, _, frac = raw.replace(',', '').partition('.')
    places = _money_scale[unit]
    if frac[places:].strip('0'):
        raise ValueError('精度超出分，不作舍入')
    return int(whole + frac[:places].ljust(places, '0'))


def _money_yuan(fen):
    return f'{fen // 100}.{fen % 100:02d}' if fen is not None else ''


def _money_alerts(selected, detail, rows, graph, warn):
    """Only compare like scopes along a verified path, never across manually assigned project IDs alone."""
    checks = {
        '财政预算': {'采购预算', '最高限价', '成交金额', '合同金额'},
        '采购预算': {'最高限价', '成交金额', '合同金额'},
        '最高限价': {'成交金额', '合同金额'},
        '成交金额': {'合同金额'},
    }
    for src, (role, limit) in detail.items():
        if role not in checks:
            continue
        pending = [src]
        reached = {src}
        candidates = {}
        lot = rows[src]['标包']
        amounts = selected if lot in _money_whole else detail
        while pending:
            for dst in graph.get(pending.pop(), ()):
                if dst in reached:
                    continue
                reached.add(dst)
                pending.append(dst)
                if dst not in amounts or amounts[dst][0] not in checks[role]:
                    continue
                if lot not in _money_whole and lot != rows[dst]['标包']:
                    continue
                key = (amounts[dst][0], rows[dst]['轮次'])
                candidates.setdefault(key, []).append(dst)
        for (target, _), ids in sorted(candidates.items()):
            actual = sum(amounts[n][1] for n in ids)
            if actual > limit:
                warn('超额复核', [src, *ids], f'已关联{target} {_money_yuan(actual)} 元超过{role} '
                     f'{_money_yuan(limit)} 元，请核对标包、调整文件及金额口径')


def _money_reconcile(nodes, edges):
    """Inputs have been filtered to the cut-off date by the caller. Keep the original nodes immutable."""
    rows, info, warnings, totals = {}, {}, [], []
    values, roles, scopes, docs = {}, {}, {}, {}
    graph, revisions, replaced, blocked = {}, {}, set(), set()
    aliases, copies = {}, {}

    def warn(code, ids, msg):
        ids = sorted(set(ids))
        warnings.append({'代码': code, '项目号': '|'.join(sorted({rows[k]['项目号'] for k in ids})),
                         '节点号': '|'.join(ids), '说明': msg})

    def mark(k, status, msg, code=''):
        rows[k].update(处理=status, 说明=msg)
        if code:
            warn(code, [k], msg)

    def dim(k):
        return tuple(rows[k][x] for x in ('项目号', '实施地区', '采购人', '年度'))

    def slot(k):
        r = rows[k]
        return (*dim(k), r['轮次'], r['类型'], roles.get(k, ''), r['标包'])

    for n in sorted(nodes, key=lambda item: item['节点号']):
        k, typ = n['节点号'], n['类型']
        if k in info:
            raise ValueError('金额对账节点号重复 ' + k)
        info[k] = n
        amount = n.get('金额')
        row = rows[k] = {x: str(n.get(x) or '').strip() for x in
                         '节点号 项目号 项目名称 实施地区 采购人 年度 轮次 标包 类型 业务编号 金额 单位 币种 金额性质'.split()}
        row.update(金额='' if amount is None else str(amount), 金额元='', 处理='', 说明='')
        action = n.get('动作') or '原始'
        role = _money_roles.get(typ, {}).get(row['金额性质'])
        if n.get('已核') is not True:
            mark(k, '不计', '节点未核，不参与汇总', '节点待核' if amount not in ('', None) else '')
            continue
        if action in _money_stop:
            mark(k, '不计', '终止类记录仅用于核对对应版本')
            continue
        if amount in (None, ''):
            mark(k, '不计', '未列明金额，不按零元处理', '缺金额' if typ in _money_roles else '')
            continue
        if not role:
            mark(k, '不计', '类型与金额性质不属项目金额口径，原值仅作背景', '口径排除')
            continue
        roles[k] = role
        try:
            values[k] = _money_fen(amount, row['单位'], row['币种'])
        except ValueError as exc:
            mark(k, '不计', str(exc), '金额待核')
            continue
        row['金额元'] = _money_yuan(values[k])
        required = ['项目号', '采购人', '实施地区', '年度', '标包', '业务编号']
        if typ in ('招标', '结果', '合同'):
            required.append('轮次')
        missing = [f for f in required if not present(row[f])]
        if missing or not re.fullmatch('[0-9]{4}', row['年度']):
            mark(k, '不计', '需补项目范围字段 ' + ('、'.join(missing) or '四位年度'), '范围待核')
            continue
        if (action not in ('原始', '更正', '调整') or
                (typ == '预算' and action == '调整' and row['金额性质'] != '调整后预算')):
            mark(k, '不计', '调整须明确调整后预算全额，禁止按增减额推算', '调整待核')
            continue
        # Equal documents republished by other sources share the same logical slot.
        supplier = n.get('供应商') if typ in ('结果', '合同') else ''
        same = (*slot(k), row['业务编号'], values[k], action, supplier)
        aliases[k] = copies.setdefault(same, k)
        if aliases[k] != k:
            mark(k, '重复', '同业务、标包、轮次及折算金额，归入 ' + aliases[k])
        else:
            scopes.setdefault(slot(k)[:-1], []).append(k)
        source = n.get('原件摘要') or n.get('链接')
        if source and present(n.get('定位')):
            docs.setdefault((source, n['定位'], role), set()).add(aliases[k])

    for ids in docs.values():
        if len({slot(k) for k in ids}) > 1:
            warn('原件复用待核', ids, '同一原件同定位复用于不同项目或标包，请补行列定位后重核')
            blocked.update(ids)

    for e in edges:
        a, b, rel = e['上游'], e['下游'], e['关系']
        if e.get('已核') is not True or any(info.get(i, {}).get('已核') is not True for i in (a, b)):
            continue
        x, y = aliases.get(a, a), aliases.get(b, b)
        if x == y or dim(x) != dim(y):
            continue
        lhs, rhs = rows[x], rows[y]
        if lhs['轮次'] and rhs['轮次'] and lhs['轮次'] != rhs['轮次']:
            continue
        if rel == '确定结果' and info[b].get('动作') in _money_stop:
            rel = '终止'
        if rel in ('更正', '预算调整', '终止'):
            if x not in aliases:
                continue
            same = lhs['标包'] == rhs['标包'] and lhs['轮次'] == rhs['轮次']
            action = info[b].get('动作')
            old, new = str(info[a].get('日期') or ''), str(info[b].get('日期') or '')
            if not same or not old or new < old:
                warn('变更待核', [x, y], '变更范围或时序不一致，未替代原值')
                continue
            if rel == '终止' and action in _money_stop and (
                    lhs['类型'] == rhs['类型'] or (lhs['类型'], rhs['类型']) == ('招标', '结果')):
                replaced.add(x)
            elif y in aliases and slot(x) == slot(y) and (
                (rel == '预算调整' and action == '调整' and rhs['金额性质'] == '调整后预算')
                or (rel == '更正' and (action == '更正' or action == '调整' and rhs['类型'] != '预算'))
            ):
                revisions.setdefault(y, set()).add(x)
                replaced.add(x)
                # Earlier linked notices remain available for the corrected limit check.
                graph.setdefault(y, set()).add(x)
                graph.setdefault(x, set()).add(y)
            else:
                blocked.add(x)
                warn('变更待核', [x, y], '变更缺少可比全额或有效动作，暂停采用对应金额')
        elif rel in ('预算安排', '采购意向', '招标实施', '确定结果', '签订合同'):
            if lhs['标包'] == rhs['标包'] or lhs['标包'] == '项目整体':
                graph.setdefault(x, set()).add(y)

    # Changes must lead back to an original amount through one unambiguous chain.
    # A cycle or two different predecessors must not produce a current amount.
    valid, children, stack = set(), {}, []
    for k in aliases:
        if aliases[k] != k:
            continue
        previous = revisions.get(k, set())
        if len(previous) == 1:
            children.setdefault(next(iter(previous)), []).append(k)
        elif (not previous and info[k].get('动作') not in ('更正', '调整')
                and rows[k]['金额性质'] != '调整后预算'):
            stack.append(k)
    while stack:
        k = stack.pop()
        valid.add(k)
        stack.extend(children.get(k, []))

    # A visible, unresolved adjustment makes even an otherwise verified original stale.
    holds = {}
    for k,n in info.items():
        if (n['类型']=='预算' and (n.get('动作')=='调整' or n.get('金额性质')=='调整后预算')
                and aliases.get(k) not in valid):
            holds.setdefault(dim(k), []).append(k)
    selected, detail = {}, {}
    for key, ids in sorted(scopes.items()):
        lots = {}
        for k in ids:
            r = rows[k]
            if k not in valid:
                mark(k, '不计', '缺同范围且已核的变更关系，未采用新金额', '变更待核')
            elif k in replaced:
                mark(k, '历史', '对应版本已被替代或终止')
            else:
                lots.setdefault(r['标包'], []).append(k)
        active = [k for group in lots.values() for k in group]
        if not active:
            continue
        whole = set(lots) & _money_whole
        parts = [k for k in active if rows[k]['标包'] not in _money_whole]
        reason = ''
        if rows[active[0]]['类型']=='预算' and any(
                (not rows[x]['标包'] or rows[x]['标包'] in _money_whole or whole or rows[x]['标包'] in lots)
                for x in holds.get(dim(active[0]), [])):
            reason = '存在未串联或待核的预算调整，暂停显示当前预算'
            warn('变更待核', active, reason)
        elif any(k in blocked for k in active) or any(len(group) > 1 for group in lots.values()):
            reason = '同一标包存在不同金额、业务编号或待核变更，未取最大或最新值'
        elif '未分包' in whole and len(lots) > 1:
            reason = '未分包与其他范围同时出现，需确认实际分包情况'
        elif len({rows[k]['业务编号'] for k in parts}) > 1:
            reason = '分包业务编号不同，需统一同阶段项目采购编号后再汇总'
        used = lots['项目整体'] if '项目整体' in whole else active
        amount = sum(values[k] for k in used)
        if not reason and whole and parts and sum(values[k] for k in parts) > amount:
            reason = '已核标包金额合计超出同阶段项目整体金额'
        if reason:
            if not reason.startswith('存在未串联'):warn('金额冲突', active, reason)
            for k in active:
                mark(k, '待核', reason)
        else:
            included = set(used)
            for k in active:
                detail[k] = (roles[k], values[k])
                if k in included:
                    selected[k] = detail[k]
                    mark(k, '计入', '仅计入本阶段本口径')
                else:
                    mark(k, '仅明细', '已取同阶段整项，不重复加计标包')
        r = rows[used[0]]
        total = {f: r[f] for f in '项目号 项目名称 实施地区 采购人 年度 轮次'.split()}
        total.update(阶段=r['类型'], 金额性质=key[-1], 金额元='' if reason else _money_yuan(amount),
                     取值范围='待核' if reason else (r['标包'] if whole else '已核标包小计'),
                     节点号='|'.join(sorted(active if reason else used)), 状态='待核' if reason else '已核')
        totals.append(total)
    # Compare parallel caps in the same verified notice only. The extra links are local
    # checks, never emitted as evidentiary relationships.
    notices = {}
    for k, (role, _) in detail.items():
        if role not in ('最高限价', '采购预算'):
            continue
        source = info[k].get('原件摘要') or info[k].get('链接')
        if source:
            notice = (*dim(k), rows[k]['轮次'], rows[k]['业务编号'], source)
            notices.setdefault(notice, {}).setdefault(role, []).append(k)
    for pair in notices.values():
        for k in pair.get('采购预算', ()):
            lots = [j for j in pair.get('最高限价', ())
                    if rows[k]['标包'] == rows[j]['标包'] or rows[k]['标包'] == '项目整体']
            graph.setdefault(k, set()).update(lots)
    _money_alerts(selected, detail, rows, graph, warn)
    return {'明细': list(rows.values()), '汇总': totals,
            '提示': sorted(warnings, key=lambda item: (item['项目号'], item['节点号'], item['代码']))}
