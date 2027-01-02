"""Strict offline checks for a newly collected primary document. Never issues an upload permit."""


def _discovery_clean(value):
    import unicodedata
    raw = unicodedata.normalize('NFKC', value)
    return re.sub(r'\s+|[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]', '', raw)


# The known municipal-office filing prefix can look like a landline once
# punctuation is removed. Require the first line, office and same-year number.
_discovery_sx_registry = re.compile(
    r'^ZJDC01-(20[0-9]{2})-[0-9]{4}(?=绍兴市人民政府办公室(?:文件)?绍政办[发规函通告]'
    r'(?:〔\1〕|\[\1\])第?[1-9][0-9]{0,7}号)')


def _discovery_sensitive(text):
    from urllib.parse import unquote
    t = _discovery_clean(unquote(text))
    return bool(_BOARD_PRIVATE.search(t) or re.search(
        r'(?i)联系人|联系方式|联系电话|咨询电话|手机号码?|个人信息|身份证号?|电子邮箱|传真[:：]|微信号|'
        r'内部资料|内部文件|不予公开|不得公开|不公开|工作秘密|国家秘密|机密|绝密|'
        r'[a-z0-9_.+-]{1,100}@[a-z0-9_.-]{1,150}\.[a-z]{2,}|(?<![0-9])0[0-9]{2,3}-?[0-9]{7,8}(?![0-9])|'
        r'(?<![0-9])1[3-9][0-9]{9}(?![0-9])|(?<![0-9])[1-9][0-9]{16}[0-9x](?![0-9])',
        re.sub(r'[\-—–·()]', '', _discovery_sx_registry.sub('', t, count=1))))


def _discovery_read(folder, rel, sha, pdf):
    """Read each local file once from a verified handle. Refuse hidden aliases and sparse oversized inputs."""
    label = 'NEW_BYTES 原件或详情页路径、大小、内容或摘要不符'
    check = _board_check
    check(_evidencecare_rel(rel) == rel and rel.startswith('evidence/') and
          all(not part.startswith('.') for part in rel.split('/')) and
          rel.lower().endswith('.pdf' if pdf else ('.html', '.htm')) and re.fullmatch('[a-f0-9]{64}', sha), label)
    path = folder/rel
    stamp = _evidencecare_stat(path)
    check(0 < stamp[2] <= (24 if pdf else 4) * 1024**2, label)
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as handle:
        first = _evidencecare_handle(handle, stamp, '证据')
        raw = handle.read(stamp[2]+1)
        check(_evidencecare_handle(handle, stamp, '证据') == first and len(raw) == stamp[2] and
              _evidencecare_stat(path) == stamp and hashlib.sha256(raw).hexdigest() == sha, label)
    check(not _content_warning(dict(路径=rel, 大小=len(raw)), raw[:65536], raw[-65557:]), label)
    return raw, stamp


def _discovery_portal(raw, p):
    from html.parser import HTMLParser
    from urllib.parse import urljoin, unquote
    text, targets, hidden, files = [], set(), [], set()
    label = 'NEW_LINK 缺少详情页对本件 PDF 的可核实直接链接'
    class Portal(HTMLParser):
        def handle_starttag(self, tag, attrs):
            d = dict(attrs)
            if tag == 'base' and d.get('href'):
                _board_check(urljoin(p['详情链接'], d['href']) == p['详情链接'], label)
            if tag in ('script','style','template','noscript','textarea','head','svg') or 'hidden' in d or (
                    d.get('aria-hidden') == 'true' or re.search('display:none|visibility:hidden',
                    _discovery_clean(d.get('style') or '').lower())):
                if tag not in ('br','meta','img','input','link','hr','source','base'):hidden.append(tag)
                return
            if hidden:return
            if tag in ('a','iframe','embed','object'):
                href = d.get({'a':'href','object':'data'}.get(tag,'src'))
                if href and not re.search(r'[\x00-\x1f\\]', href):
                    url = urljoin(p['详情链接'], href.strip())
                    path = unquote(urlsplit(url).path)
                    if re.search(r'\.(?:pdf|docx?|xlsx?|zip|ofd)$', path, re.I):files.add(url)
                    if '/document/download?' in url:files.add(url)
                    if url == p['原文链接']:
                        _board_check(not re.search('附件|附表|附录|汇编|合订|公报|gazette',path,re.I), label)
                        targets.add(url)
        def handle_endtag(self, tag):
            if hidden and hidden[-1] == tag:hidden.pop()
        def handle_data(self, data):
            if not hidden:text.append(data)
    try:
        html = raw.decode('utf-8-sig')
    except UnicodeError:
        html = raw.decode('gb18030')
    parser = Portal()
    parser.feed(html)
    parser.close()
    _board_check(targets and not files-targets, label)
    if '/document/download?' in p['原文链接']:
        _board_check(_acq_text(raw,p['详情链接'])==[p['原文链接']],label)
    visible = _discovery_clean(''.join(text))
    _board_check(not re.search(r'附件[0-9一二三四五六七八九十]|附表|附录|征求意见稿|仅供参考|内部资料|不予公开|不公开', visible),
                 'NEW_CONTAINER 详情页提示另有资料或受限，须单独核对')
    return visible


def _discovery_pdf(raw, pages):
    """Bounded classic-PDF reader. Unsupported or ambiguous containers go to manual review."""
    import zlib
    failure = 'NEW_PDF 原件结构、页树、文本层或安全属性须另核'
    def need(test):
        _board_check(test, failure)
    end = re.search(rb'startxref\s+([0-9]{1,10})\s+%%EOF\s*\Z', raw)
    need(end and re.match(rb'%PDF-(?:1\.[0-7]|2\.0)[\r\n]', raw))
    xref = int(end[1])
    table, marker, trailer = raw[xref:end.start()].partition(b'trailer')
    need(marker and table.startswith(b'xref') and len(table) <= 1024**2 and len(trailer) <= 65536)
    need(not re.search(rb'/(?:Encrypt|Prev|XRefStm)\b|#[0-9A-Fa-f]{2}', trailer))
    root = re.findall(rb'/Root\s+(\d{1,7})\s+0\s+R\b', trailer)
    need(len(root) == 1)
    lines = iter(table.splitlines())
    need(next(lines).strip() == b'xref')
    offsets = []
    for line in lines:
        if not line.strip():continue
        section = re.fullmatch(rb'(\d{1,7})\s+(\d{1,6})', line.strip())
        need(section and int(section[2]) <= 16000)
        for i in range(int(section[1]), int(section[1])+int(section[2])):
            r = re.fullmatch(rb'([0-9]{10})\s+([0-9]{5})\s+([nf])', next(lines, b'').strip())
            need(r)
            if r[3] == b'n':
                need(i and r[2] == b'00000' and 0 < int(r[1]) < xref)
                offsets.append((int(r[1]), i))
    need(0 < len(offsets) <= 16000)
    offsets.sort()
    headers, streams = {}, {}
    for (start, key), (stop, _) in zip(offsets, offsets[1:]+[(xref, 0)]):
        piece = raw[start:stop].strip()
        need(key not in headers and piece.endswith(b'endobj') and
             re.match(str(key).encode()+rb'\s+0\s+obj\b', piece))
        block = piece[:-6].strip()
        stream = re.search(rb'\bstream\r?\n', block)
        head = block[:stream.start()] if stream else block
        need(len(head) < 1024**2 and not re.search(
            rb'/(?:JavaScript|JS|Launch|OpenAction|AA|AcroForm|EmbeddedFiles?|Filespec|RichMedia|'
            rb'XFA|XRef|ObjStm|Encrypt|SubmitForm|GoToR|ImportData|URI)\b|#[0-9a-fA-F]{2}|\bendobj\b', head))
        headers[key] = head
        if stream:
            need(block.endswith(b'endstream'))
            streams[key] = block[stream.end():-9]
    catalog = headers[int(root[0])]
    roots = re.findall(rb'/Pages\s+(\d{1,7})\s+0\s+R\b', catalog)
    need(len(roots) == 1 and re.search(rb'/Type\s*/Catalog\b', catalog))
    seen, order = set(), []
    def visit(key, depth):
        need(depth < 16 and key not in seen)
        seen.add(key)
        node = headers[key]
        if re.search(rb'/Type\s*/Page\b', node):
            order.append(key)
            return 1
        count = re.search(rb'/Count\s+(\d{1,6})\b', node)
        kids = re.search(rb'/Kids\s*\[([^\]]+)\]', node)
        need(count and kids and re.search(rb'/Type\s*/Pages\b', node))
        ids = re.findall(rb'(\d{1,7})\s+0\s+R\b', kids[1])
        need(ids and sum(visit(int(n), depth+1) for n in ids) == int(count[1]))
        return int(count[1])
    need(visit(int(roots[0]), 0) == len(pages))
    remaining = 16 * 1024**2
    def decode(key):
        nonlocal remaining
        header, data = headers[key], streams[key]
        if b'/Filter' in header:
            need(re.search(rb'/Filter\s*(?:\[\s*)?/FlateDecode\b', header))
            dec = zlib.decompressobj()
            data = dec.decompress(data, remaining+1)
            need(dec.eof and not dec.unused_data.strip())
        remaining -= len(data)
        need(remaining >= 0)
        return data
    unicode_font = re.search(rb'/Uni(?:GB|CNS)-(?:UCS2|UTF16)-[HV]\b',raw)
    for key,page in zip(order, pages):
        refs = re.search(rb'/Contents\s*(\[[^\]]+\]|\d{1,7}\s+0\s+R\b)', headers[key])
        need(refs)
        ids = re.findall(rb'(\d{1,7})\s+0\s+R\b', refs[1])
        need(0 < len(ids) <= 256)
        visible = b'\n'.join(decode(int(i)) for i in ids)
        need(re.search(rb'\bBT\b', visible) and re.search(rb'\bTf\b', visible) and
             re.search(rb'\b(?:Tj|TJ)\b', visible) and
             re.search(rb'\bET\b', visible))
        literal = ''.join(x.decode('latin1') for x in re.findall(rb'\(([^()\r\n]{1,500})\)', visible))
        _board_check(not _discovery_sensitive(literal), 'NEW_PRIVACY 原件疑含敏感信息')
        # For direct Unicode text, reject substituted page transcriptions even with a new valid file hash.
        direct = []
        for hextext in re.findall(rb'<([a-fA-F0-9]{4,65536})>\s*Tj\b', visible):
            if len(hextext)%4:continue
            line = bytes.fromhex(hextext.decode()).decode('utf-16be', 'replace')
            direct.append(_discovery_clean(line))
        decoded = ''.join(direct)
        if unicode_font and re.search('[\u3400-\u9fff]{4}',decoded):
            _board_check(all(t in page for t in direct if t), 'NEW_TEXT 逐页文本与可直接回读的正文不符')
            _board_check(not _discovery_sensitive(decoded), 'NEW_PRIVACY 原件疑含敏感信息')
        else:
            # CID documents require externally verified transcriptions. Still reject empty text operators.
            strings = re.findall(rb'<([0-9A-Fa-f\s]+)>',visible)
            need(len(literal) + sum(len(t)//2 for t in strings) >= len(page)//2)


def _discovery_identity(p, area, html, pages, plan, *, verified_header=None):
    check = _board_check
    title, agency, number, basis, kind = [_discovery_clean(p[k]) for k in
                                            ('标题','制发机关','本件文号','效力依据','文种')]
    parts = area.split('/')
    if area == '国家':
        issuer = re.match(r'(?:中华人民共和国|国务院|国家|中国民用航空局|中央)', agency)
    else:
        # A district issuer may print its superior city or province as part of its official name.
        # Only a contiguous suffix of the approved administrative chain is valid.
        names = [''.join(parts[i:]) for i in range(len(parts))]
        prefix = next((v for v in names if agency.startswith(v)), '')
        office = agency[len(prefix):].replace('城市管理','城管').replace('市场监督','市监')
        issuer = prefix and not re.search('街道|乡镇|区|县|旗|市(?!监)|自治州', office)
    check(p['发文地区'] == area and issuer and agency in pages[0] and
          (verified_header == (agency,number) or re.search(r'(?:发布机构|发布单位|制发机关|发文机关|发文机构|发文单位|发布机关):?'+re.escape(agency)+r'(?!办公室|委员会|人民政府|厅|局|办)',html)) and
          re.search('政府|局|厅|委|部|办|人大|人民代表大会|国务院|署', agency),
          'NEW_REGION 地区、机关或发文级别不符')
    check(len(title) >= 8 and title in html and title in pages[0] and kind in title and
          re.fullmatch(r'通知|通告|公告|意见|办法|规定|规划|方案|决定|条例|细则|措施|规程|规则|预案|指引',kind) and
          re.search(r'低空|无人机|无人驾驶航空器|通用航空|eVTOL', ''.join(pages), re.I),
          'NEW_TITLE 政策标题、文种或主题未能相互印证')
    check(_policy_number(number) and (verified_header == (agency,number) or re.search(r'(?<!引用)(?<!相关)(?:文号|文件号|发文字号|发文编号|发文文号):?'+re.escape(number), html)),
          'NEW_NUMBER 详情页未能明确指认本件文号')
    head = pages[0]
    ix = head.find(number)
    before = head[:ix]
    check(0 <= ix <= 240 and ix <= head.index(title)+len(title)+15 and
          not re.search(r'根据|依据|按照|对照|参照|转发|援引|引用|〔\d{4}〕\d+号',before),
          'NEW_NUMBER 正文页首未明确本件文号或疑为所引文号')
    full = ''.join(pages)
    check(not re.search(r'征求意见|草稿|草案|送审稿|讨论稿|拟稿|政策解读|招标公告|采购公告|采购意向|成交公告|'
                        r'公报|汇编|合订|合刊|gazette|附件|附表|附录|原件另附|另行下载', full, re.I)
          and not re.search(r'公报|汇编|合刊|合订|gazette|附件|附表|附录', p['原件路径'], re.I),
          'NEW_CONTAINER 疑似非正式政策、附件或汇编，请单独复核')
    check(p['状态'] in ('有效','现行有效') and basis in html and
          re.fullmatch(r'(?:有效性|效力状态|文件效力|时效性|效力|文件状态):?'+p['状态'], basis) and
          not re.search(r'已废止|部分废止|部分修改|已修改|已失效|已过期|已届满|已修订|停止执行|尚未生效|'
                        r'(?:有效性|效力状态|文件效力|时效性|文件状态):?(?:无效|失效|过期|废止|待核|拟废止)',html),
          'NEW_VALIDITY 缺正式现行效力标记，或页面有变更提示')
    def pattern(day,stamp=False):
        tail=r'(?:日|(?=(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?![:\d]))|(?!\d))' if stamp else r'(?:日|(?!\d))'
        return fr'{day.year}(?:年|[-./])0?{day.month}(?:月|[-./])0?{day.day}{tail}'
    start, end = iso(plan['开始']), iso(plan['基准日'])
    pub, applied, limit = iso(p['公布']), iso(p['施行']), iso(p['届满']) if p['届满'] else None
    check(start and end and pub and applied and start <= pub <= end and applied <= end
          and re.search(r'(?:发[布文]|公[布开])(?:日期|时间)?:?'+pattern(pub,True),html)
          and (re.search(pattern(applied)+r'(?:之日)?起?(?:施行|实施|生效|试行|执行)',full) or
               pub == applied and re.search(r'自(?:公布|发布)(?:之日|日)起(?:施行|实施|生效|试行|执行)',full))
          and (bool(limit and limit >= end and re.search(r'(?:有效期至|有效期截止至|施行至|执行至|至)'+pattern(limit),full)) if p['届满']
               else not re.search(r'有效期|施行至|执行至|试行期|期满失效|届满',full+html)),
          'NEW_DATE 发布、施行、期限或批次时间窗须另核')


def _discovery_check(folder, job, attempt, packet, vid, *, issued=False):
    """Return one row only after two independent files match. Caller enforces scope, host and quota."""
    import zlib
    check, p = _board_check, packet
    shape = 'NEW_FIELDS 本件核验字段缺失、格式或取值异常'
    reason = shape
    try:
        strings = '详情链接 详情路径 详情摘要 原文链接 原件路径 摘要值 发文地区 发文层级 制发机关 标题 本件文号 文种 公布 施行 届满 状态 效力依据'.split()
        flags = '逐页可读 独立主件 文号归属 无敏感信息 允许公开 效力已核'.split()
        check(isinstance(p,dict) and set(p) == set(strings+'详情状态 原件状态 大小 页数 逐页文本 逐项核验'.split())
              and all(isinstance(p[k],str) and (k=='届满' or present(p[k])) and p[k] == p[k].strip()
                      and len(p[k]) <= (2048 if k.endswith('链接') else 256) for k in strings)
              and isinstance(vid,str) and re.fullmatch('V[0-9]{3}',vid) and vid != 'V000'
              and type(p['大小']) is int and p['大小'] > 0, shape)
        check(isinstance(p['逐项核验'],dict) and set(p['逐项核验']) == set(flags) and
              all(p['逐项核验'][k] is True for k in flags), 'NEW_REVIEW 缺少逐项实核或公开归档许可')
        for k in strings:
            _board_text(p[k])
        reason = 'NEW_SOURCE 需两项稳定的公开政务 HTTPS 来源及真实成功响应'
        check(all(_policy_url(p[k]) == p[k] and p[k].startswith('https://') for k in ('详情链接','原文链接')) and
              (p['详情链接'] == p['原文链接']) == issued and all(type(p[k]) is int and p[k] == 200 for k in ('详情状态','原件状态')), reason)
        reason = 'NEW_VISIT 登记来源或尝试状态与本件不符'
        check(re.fullmatch(r'检索日志:S[0-9]{4}',attempt['编号']) and
              re.fullmatch('[a-f0-9]{32}',attempt['采集号']) and attempt['结果']=='进展' and
              type(attempt.get('HTTP状态')) is int and attempt['HTTP状态'] == 200 and
              (attempt['网址'],attempt['证据'],attempt['摘要值']) in (
                  (p['详情链接'],p['详情路径'],p['详情摘要']), (p['原文链接'],p['原件路径'],p['摘要值'])),
              'NEW_VISIT 需本票内可追溯到详情页或 PDF 的真实进展')
        reason = shape
        pages = p['逐页文本']
        check(type(p['页数']) is int and 1 <= p['页数'] <= 80 and isinstance(pages, list)
              and len(pages) == p['页数'] and all(isinstance(t,str) and 1 <= len(t) <= 30000 for t in pages)
              and sum(map(len,pages)) <= 600000, 'NEW_TEXT 缺逐页核验文本或页数超限')
        pages = [_discovery_clean(t) for t in pages]
        check(all(len(re.findall('[\u3400-\u9fff]',t)) >= 8 and '\ufffd' not in t and '\0' not in t
                  for t in pages), 'NEW_TEXT 存在空白页、乱码或不可核对的页面')
        check(not any(_discovery_sensitive(p[k]) for k in ('制发机关','标题','本件文号','原文链接','详情链接')) and
              not _discovery_sensitive(''.join(pages)), 'NEW_PRIVACY 疑含联系方式、敏感信息或受限内容')
        folder = _evidencecare_path(folder,'dir')
        plan = read(_evidencecare_path(folder/'plan.json'))
        check(not plan.get('演练') and any(t['地区'] == job['地区'] and
              attempt['编号'] == '检索日志:'+t['任务号'] for t in plan['地区与检索组']), 'NEW_SCOPE 本件与批次地区或组别不符')
        reason = 'NEW_BYTES 证据文件缺失、被替换或无法安全读取'
        source, old = _discovery_read(folder, p['详情路径'], p['详情摘要'], False)
        pdf, original = _discovery_read(folder, p['原件路径'], p['摘要值'], True)
        check(len(pdf) == p['大小'], 'NEW_BYTES 原件字节数不符')
        reason = 'NEW_LINK 详情链接或页面格式异常'
        if issued:
            check(job['地区']==_municipal_table and p['发文层级']=='市级' and
                  p['详情路径']!=p['原件路径'] and p['详情摘要']!=p['摘要值'],reason)
            _issued_link(source,p['详情链接'],p['标题'])
            reason='NEW_IDENTITY 详情或红头与本件材料不一致'
            verified=_issuer_proof(source,p['详情链接'],p['标题'],p['逐页文本'],plan)
            check(all(p[key]==value for key,value in verified.items()),reason)
        else:
            html = _discovery_portal(source, p)
            reason = 'NEW_IDENTITY 主件身份或时间不明'
            _discovery_identity(p, job['地区'], html, pages, plan)
        reason = 'NEW_PDF 页树或文本层未能核实'
        _discovery_pdf(pdf, pages)
        reason = 'NEW_RECHECK 未通过主件复核'
        row = {k:p[k] for k in FIELDS['文件版本'].split() if k in p}
        row.update(版本号=vid, 文件号='F'+vid[1:], 地区=job['地区'], 正文='完整', 应取附件数=0,
                   原件定位=f"第1至{len(pages)}页", 公开归档=True)
        policy_key(row)
        hits, skipped = team_candidates(folder,{'文件版本':[row],'附件':[]})
        check(len(hits) == 1 and not skipped and _evidencecare_stat(folder/p['详情路径']) == old and
              _evidencecare_stat(folder/p['原件路径']) == original, 'NEW_RECHECK 原件归档条件不全或核验期间有变化')
        return row
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, StopIteration,
            AssertionError, OverflowError, zlib.error) as exc:
        if isinstance(exc,ValueError) and re.fullmatch('NEW_[A-Z_]+ [\u3400-\u9fff 、，。A-Z]+',str(exc)):raise
        raise ValueError(reason) from None
