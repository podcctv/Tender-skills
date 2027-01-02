"""Bind a public Shaoxing transport article to a primary PDF. Never grant an upload."""

_issuer_offices = {
    '绍兴市交通运输局': r'绍市交(?:发|规|函|通|告)',
    '绍兴市人民政府办公室': r'绍政办(?:发|规|函|通|告)',
    '绍兴市人民政府': r'绍政(?:发|规|函|通|令|告)',
}
_issuer_changed = (r'已废止|部分废止|部分修改|已修改|已失效|已过期|已届满|已修订|停止执行|尚未生效|'
                   r'本文有修改|失效文件|拟废止|非现行有效|暂缓执行|暂停执行')
_issuer_fields = {
    '来源': r'信息来源|文章来源|来源',
    '制发机关': r'发布机构|发布单位|制发机关|发文机关|发文机构|发文单位|发布机关',
    '本件文号': r'本件文号|发文字号|发文编号|发文文号|文件号|文号',
    '状态': r'有效性|效力状态|文件效力|时效性|效力|文件状态',
    '公布': r'发布日期|发布时间|公开日期|公开时间|公布日期|公布时间',
    '施行': r'施行日期|实施日期|生效日期|执行日期|施行时间|生效时间',
    '届满': r'有效期截止至|有效期至|失效日期|届满日期',
}


def _issuer_title(title, agency=''):
    check = _board_check
    check(isinstance(title, str) and _municipal_safe(title), 'CITY_TITLE 标题待核')
    title = _discovery_clean(title)
    code = _municipal_title(title)
    check(not code and '绍兴市' in title and not re.search(
        r'根据|依据|引用|转引|参照|援引|送审稿|讨论稿|摘录|节选|转载|\.(?:pdf|docx?|ofd)(?:$|\?)', title, re.I),
          (code or 'CITY_TITLE') + ' 政策标题、文种或级别待核')
    origin = re.match(r'^《?(?:浙江省)?(绍兴市(?:人民政府(?:办公室)?|[\u3400-\u9fff]{1,16}局))关于', title)
    if origin:
        check(origin[1] in _issuer_offices and (not agency or origin[1] == agency),
              'CITY_REGION 标题与发文机关不一致')
    return title


def _issuer_number(number, agency=''):
    try:
        canonical = _policy_number(number)
    except ValueError:
        canonical = ''
    offices = [a for a, prefix in _issuer_offices.items() if re.match(prefix + r'\[', canonical)]
    _board_check(len(offices) == 1 and (not agency or offices == [agency]), 'CITY_NUMBER 文号级别或机关不明')
    return canonical


def _issuer_page(raw, page, title):
    """Only read visible, anchored fields. Source is provenance, not the issuing authority."""
    check = _board_check
    check(isinstance(page, str) and re.fullmatch(_issued_page_re, page),
          'CITY_HOST 需交通局低空政策栏目稳定详情页')
    original = title
    title = _issuer_title(title)
    doc = _municipal_parse(raw, page)
    body = ''.join(doc.parts)
    _issued_heading(doc, title)
    check(not _discovery_sensitive(body), 'NEW_SENSITIVE 详情含敏感或非公开信息')
    labels = '|'.join(_issuer_fields.values())
    # Download captions, references and surrounding prose are never metadata.
    for _, _, _, label, _ in doc.links:
        check(not re.search(r'(?:' + labels + r')(?::|现行有效|有效|$)', _discovery_clean(label)),
              'CITY_LABEL 链接标签混入元数据')
    lines = [_discovery_clean(re.sub(r'(?<=[0-9日])\s+(?=(?:[01]\d|2[0-3]):[0-5]\d)', 'T', line))
             for line in body.splitlines()]
    text = '\n'.join(line for line in lines if line)
    separators = labels + r'|统一编号|索引号|成文日期|发文日期|更新日期|浏览次数|阅读次数|浏览量|字号|字体大小|打印'
    text = re.sub(r'(?<=[号局府室委日效厅会0-9])(?=(?:' + separators + r'):)', '\n', text)
    check(not re.search(_issuer_changed + r'|征求意见|草案|送审稿|政策解读|讨论稿', _discovery_clean(text)),
          'CITY_VALIDITY 详情页存在效力变更或非正式标记')

    def field(key):
        pattern = r'(?:^|[\n;|])(' + _issuer_fields[key] + r')(:?)\n?([^\n;|]*)'
        pairs = re.findall(pattern, text)
        if not pairs:
            return '', ''
        # An empty optional field can be followed immediately by another label.
        # Never turn explicit negative statements such as 无文号 or 失效 into missing data.
        values = {'' if v in ('-', '--', '—', '——') or re.match('(?:' + separators + '):', v) else v
                  for _, _, v in pairs}
        check(len(values) == 1 and len(pairs[0][2]) <= 240, 'CITY_LABEL 详情字段有冲突或过长')
        value = values.pop()
        label, sep, _ = pairs[0]
        return (label + sep + value, value) if value else ('', '')

    source = field('来源')[1]
    agency = field('制发机关')[1]
    number = field('本件文号')[1]
    basis, state = field('状态')
    if source == '市交通运输局':
        source = '绍兴市交通运输局'
    check((source or agency) and (not source or source in _issuer_offices) and
          (not agency or agency in _issuer_offices), 'CITY_REGION 来源或发文机关级别不符')
    _issuer_title(title, agency)
    if number:
        _issuer_number(number, agency)
    check(state in ('', '现行有效', '有效'), 'CITY_VALIDITY 详情页未确认有效')

    def day(key):
        token = field(key)[1]
        if not token:
            return ''
        match = re.fullmatch('(' + _municipal_day + r')(?:T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)?', token)
        check(match, 'CITY_DATE 日期无法明确定位')
        return _municipal_date(match[1])

    published, applied, limit = map(day, ('公布', '施行', '届满'))
    check(published and (not limit or limit >= max(published, applied)), 'CITY_DATE 缺发布日期或日期冲突')
    missing = [key for key, value in [('制发机关', agency), ('本件文号', number), ('状态', state),
                                      ('施行', applied)] if not value]
    return dict(标题=original, 来源=source, 制发机关=agency, 本件文号=number, 公布=published,
                状态=state, 效力依据=basis, 施行=applied, 届满=limit, 待核=missing, 允许上传=False)


def _issuer_bare(title):
    if title.startswith('《') and title.endswith('》') and title.count('《') == title.count('》') == 1:
        return title[1:-1]
    return title


def _issuer_official(pages, title):
    """Require an identifiable, front-loaded issuer, its own number and matching title in order."""
    check = _board_check
    check(isinstance(pages, (list, tuple)) and pages and isinstance(pages[0], str), 'CITY_HEADER 缺PDF首页')
    head = _discovery_sx_registry.sub('', _discovery_clean(pages[0]), count=1)
    m = re.match(r'^(' + '|'.join(_issuer_offices) +
                 r')(?:文件)?(绍[\u3400-\u9fff]{2,7}(?:〔[0-9]{4}〕|\[[0-9]{4}\])第?[0-9]{1,8}号)', head)
    check(m, 'CITY_HEADER 缺红头、本件文号或位置不符')
    agency, number = m[1], m[2]
    _issuer_number(number, agency)
    title = _issuer_bare(_issuer_title(title, agency))
    heading = head[m.end():]
    wrapped = r'(?:' + re.escape(agency) + r')?关于印发《' + re.escape(title) + r'》的通知'
    match = re.match(r'(?:' + wrapped + '|《' + re.escape(title) + '》|' + re.escape(title) + r')', heading)
    check(match and not re.match(r'[(《]|征求意见|修订|补充规定|实施细则|解读|相关链接|清单|摘要|节选|草案|草稿|送审稿|汇编|的通知',
                                 heading[match.end():]), 'CITY_TITLE 红头与详情标题或发布形式不符')
    return agency, number


def _issuer_hint(pages, title):
    """Never echo an unverified token, free text, URL, or a citation."""
    try:
        agency, number = _issuer_official(pages, title)
    except ValueError:
        agency, number = '', ''
    return dict(机关线索=agency, 文号线索=number, 定位='PDF首页红头' if number else '',
                仅供复核=True, 允许上传=False)


def _issuer_proof(raw, page, title, pages, plan):
    """Cross-check the red header, article status, scope and PDF dates, without inferring permission."""
    check = _board_check
    meta = _issuer_page(raw, page, title)
    agency, number = _issuer_official(pages, title)
    check(not meta['制发机关'] or agency == meta['制发机关'], 'CITY_REGION 页面与红头机关不符')
    check(not meta['本件文号'] or _issuer_number(meta['本件文号']) == _issuer_number(number),
          'CITY_NUMBER 页面与红头本件文号不符')
    check(meta['状态'] in ('有效', '现行有效'), 'CITY_VALIDITY 详情缺少明确有效标志')
    check(re.search(r'\[([0-9]{4})\]', _issuer_number(number))[1] <= meta['公布'][:4],
          'CITY_DATE 红头文号年份晚于公开日期')
    check(1 <= len(pages) <= 80 and all(isinstance(p, str) and 0 < len(p) <= 30000 for p in pages)
          and sum(map(len, pages)) <= 600000, 'NEW_TEXT 页数或逐页文本异常')
    visible = _discovery_clean(''.join(_municipal_parse(raw, page).parts))
    clean_pages = [_discovery_clean(p) for p in pages]
    full = ''.join(clean_pages)
    check(all(len(re.findall('[\u3400-\u9fff]', p)) >= 8 and '\ufffd' not in p and '\0' not in p
              for p in clean_pages), 'NEW_TEXT 存在空白或不可读页')
    check(not _discovery_sensitive(full), 'NEW_SENSITIVE PDF含敏感或非公开信息')
    check(not re.search(r'附件|附表|附录|另行下载|汇编|合订|政府公报', visible),
          'NEW_CONTAINER 详情页提示附件或汇编')
    check(not re.search(_issuer_changed, full), 'CITY_VALIDITY 正文含变更标记')
    check(not re.search(r'自(?:公布|发布)(?:之日|日)起(?:施行|实施|生效|试行|执行)', full),
          'CITY_DATE 不以栏目挂网日代替正式公布日或施行日')
    info = dict(标题=meta['标题'], 本件文号=number, 制发机关=agency, 发文地区=_municipal_table,
                详情链接=page, 原文链接=page, 文种=re.findall(_municipal_kind, meta['标题'])[-1],
                公布=meta['公布'], 状态=meta['状态'], 效力依据=meta['效力依据'], 施行=meta['施行'], 届满=meta['届满'])
    info = _city_dates(info, clean_pages)
    # Keep the column's exact spelling in the packet. Only the visible comparison
    # can discard one outer pair of book-title marks on both sides of the title.
    subject = _issuer_bare(_discovery_clean(meta['标题']))
    _discovery_identity(dict(info, 标题=subject, 原件路径='main.pdf'), _municipal_table, visible,
                        clean_pages, plan, verified_header=(agency, number))
    return info
