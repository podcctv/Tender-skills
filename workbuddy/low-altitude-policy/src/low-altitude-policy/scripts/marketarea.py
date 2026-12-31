# Offline area assignment. Parent codes come from the catalog, never from name or code prefixes.
_marketarea_priorities = ('P0', 'P1', 'P2', '观察', '待核', '存量', '关闭')


def _marketarea_locations(year):
    _board_check(type(year) is int, '区划年份应为整数')
    data, paths = _catalog(year)
    nodes, lookup = {}, {}
    for code in sorted(paths):
        name, parent, level = data.get(code, ('国家', '', 0))
        nodes[code] = dict(代码=code, 名称=name, 上级=parent, 层级=_CAT_LVL[level], 路径=paths[code],
                           区划提示='仅单列省级' if code in _CAT_OUT else '')
        lookup[paths[code]] = code
    # Not a catalog path. It may receive unresolved items, never a synthetic region.
    nodes['UNPLACED'] = dict(代码='UNPLACED', 名称='待定位', 上级=_CAT_ROOT, 层级='待定位',
                              路径='待定位', 区划提示='待核实施地区，不计入有线索地区')
    return nodes, lookup


def _marketarea_resolve(row, nodes, lookup):
    area = row.get('实施地区')
    code = row.get('行政代码')
    if code not in (None, '') and (type(code) is not str or code not in nodes or code == 'UNPLACED'):
        return 'UNPLACED', '行政代码不在所选底册，核六位代码及年度'
    if area in (None, ''):
        if not code:
            return 'UNPLACED', '缺实施地区，查项目地点原文'
    elif type(area) is not str or area not in lookup:
        if isinstance(area, str) and area in _catalog_routes()[0]:
            return 'UNPLACED', '其他年度有此路径，先核生效日及历史归属'
        return 'UNPLACED', '未匹配完整实施路径，核上级、功能区或跨地区范围'
    elif code and code != lookup[area]:
        return 'UNPLACED', '实施路径与行政代码冲突，回查项目原件'
    else:
        code = lookup[area]
    return code, nodes[code]['区划提示']


def _marketarea_rollup(rows, year):
    """Enrich input rows in place. Count each clue once, but each project once per subtree."""
    _board_check(isinstance(rows, list), '商机明细应为列表')
    nodes, lookup = _marketarea_locations(year)
    fields = ('区划代码', '区划路径', '区划提示')
    seen = {}
    for row in rows:
        _board_check(isinstance(row, dict) and present(row.get('线索号')), '汇总须提供线索号')
        _board_check(type(row.get('项目成立', True)) is bool, '项目成立须为布尔值')
        _board_check(not row.get('项目成立', True) or present(row.get('项目键')), '项目成立须提供项目键')
        _board_check(row.get('优先级') in _marketarea_priorities, '商机优先级不在约定范围')
        clue = row['线索号']
        if clue in seen:
            # A repeated export can be harmless. Never choose a winner between conflicting snapshots.
            left, right = ({k: v for k, v in item.items() if k not in fields} for item in (seen[clue], row))
            _board_check(left == right, '同一线索号内容冲突，须先复核')
        else:
            seen[clue] = row

    projects = {}
    for code, node in nodes.items():
        node.update(dict.fromkeys(_marketarea_priorities, 0))
        node.update(本级线索=0, 辖区线索=0, 辖区项目=0, 辖区已核=0, 有线索地区=0)
        projects[code] = set()
    for row in rows:
        code, note = _marketarea_resolve(row, nodes, lookup)
        row.update(区划代码=code, 区划路径=nodes[code]['路径'], 区划提示=note)
    for row in seen.values():
        code = row['区划代码']
        first = code != 'UNPLACED' and nodes[code]['本级线索'] == 0
        nodes[code]['本级线索'] += 1
        while code:
            node = nodes[code]
            node['辖区线索'] += 1
            node[row['优先级']] += 1
            node['辖区已核'] += int(row.get('已核') is True)
            node['有线索地区'] += int(first)
            if row.get('项目成立', True):
                projects[code].add(row['项目键'])
            code = node['上级']
    for code, node in nodes.items():
        node['辖区项目'] = len(projects[code])
        node['数据提示'] = '仅统计本次输入，覆盖待核' if node['辖区线索'] else '本次输入未见记录，覆盖待核'
    return list(nodes.values())
