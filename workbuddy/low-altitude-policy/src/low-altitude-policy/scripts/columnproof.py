"""Count distinct article anchors for one municipal column without issuing requests or approvals."""


def _column_audit(url,raw,visible=None):
    """Separate column membership from generic page links and from policy eligibility."""
    if url!=_city_transport:return {}
    doc=_municipal_parse(raw,url)
    origin=urlsplit(url)
    stem=origin.path.rsplit('/',1)[0]+'/'
    article=re.compile(re.escape(stem)+r'art/[0-9]{4}/art_[0-9a-f]{32}\.html')
    groups={}
    nav=cross=pending=repeated=local=0
    for tag,link,href,label,_ in doc.links:
        if tag!='a':continue
        if not link or '?' in href or '%' in href or '..' in href.split('/'):
            pending+=1
            continue
        try:u=urlsplit(link)
        except ValueError:
            pending+=1
            continue
        if u.scheme!='https' or u.netloc!=origin.netloc:
            cross+=1
        elif article.fullmatch(u.path):
            title=re.sub(r'\s+','',label)
            if not 2<=len(title)<=256 or not _municipal_safe(title):
                pending+=1
                continue
            local+=1
            fingerprint=hashlib.sha256(title.encode()).hexdigest()
            titles=groups.setdefault(u.path,set())
            if fingerprint in titles:repeated+=1
            titles.add(fingerprint)
        elif re.search(r'/(?:art|article|content|detail)/',u.path):
            if u.path.startswith(stem):pending+=1
            else:cross+=1
        elif u.path.endswith('/') or re.search(r'/(?:index|common_list|list)(?:_[0-9]+)?\.s?html?$',u.path):
            nav+=1
        else:pending+=1
    # A second, differing label disqualifies the whole path. Do not log raw titles or query data.
    conflicts=sum(len(titles)>1 for titles in groups.values())
    n=len(groups)-conflicts
    details=[dict(路径=path,标题摘要=next(iter(titles)) if len(titles)==1 else '',
                  状态='本栏文章' if len(titles)==1 else '标题冲突')
             for path,titles in list(groups.items())[:64]]
    result=dict(状态='已见本栏文章' if n else '未核到本栏文章',本栏文章数=n,本栏链接数=local,
                导航数=nav,跨栏目数=cross,重复数=repeated,标题冲突数=conflicts,待核数=pending,
                明细=details,明细省略数=len(groups)-len(details),仅为线索=True,
                末页确认=False,允许上传=False,总表已更改=False)
    if visible is not None:
        _board_check(type(visible) is list and len(visible)<=500 and all(
            type(row) is dict and type(row.get('链接')) is str and type(row.get('标题')) is str
            for row in visible),'可见条目格式待核')
        articles={origin._replace(path=path).geturl() for path,titles in groups.items() if len(titles)==1}
        result['可见本栏数']=len(articles.intersection(row['链接'] for row in visible if row['标题'].strip()))
    return result
