"""One public PDF from a verified Shaoxing transport detail. No CLI, archive or retry."""
_issued_page_re=r'https://jtj\.sx\.gov\.cn/col/col1229265925/dkjjzcwj/art/[0-9]{4}/art_[0-9a-f]{32}\.html'
_issued_file_re=r'(?i)\.(?:pdf|docx?|ofd|pptx?|xlsx?|zip|rar|7z|wps|rtf)(?:[?#]|$)|download(?:[/?]|$)|downfile'
_issued_exclude=(r'清单|目录|意见稿|征求意见|草案|草稿|草拟|送审稿|拟稿|讨论稿|征集稿|修订稿|修改稿|'
                 r'解读|图解|公示|汇编|合订|政府公报|宣传手册|团体标准|申请表|申报表|附录|附表|'
                 r'附件[:：]?[0-9一二三四五六七八九十]|内部|内参|涉密|秘密|保密|私密|仅限|禁止公开|'
                 r'上虞|越城|柯桥|诸暨|嵊州|新昌|滨海新区|区人民政府|县人民政府|区县|县级|区级')


def _issued_anchor(raw):
    """Check attachment cardinality even for hidden, disabled and non-anchor alternatives.
    Visibility is checked independently by the municipal reader.
    """
    from html.parser import HTMLParser
    from urllib.parse import unquote
    err='CITY_LINK 只接受原页唯一、可见、无附加操作的公开 PDF'
    class Scan(HTMLParser):
        href=None
        def handle_starttag(self,tag,attrs):
            _board_check(tag!='base',err)
            key={'a':'href','area':'href','iframe':'src','embed':'src','object':'data'}.get(tag)
            if not key:return
            a={k:v or '' for k,v in attrs}
            links=[v or '' for k,v in attrs if k==key]
            if not ('download' in a or a.get('type','').lower()=='application/pdf' or
                    any(re.search(_issued_file_re,unquote(v).strip()) for v in links)):return
            _board_check(self.href is None and tag=='a' and len(links)==1 and
                         len(attrs)==len(a) and
                         not any(k.startswith('on') or k in ('disabled','ping','referrerpolicy') for k in a)
                         and a.get('aria-disabled','').lower()!='true',err)
            self.href=links[0]
    scan=Scan()
    try:
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:text=raw.decode('gb18030')
        scan.feed(text)
        scan.close()
    except (UnicodeError,ValueError,RecursionError,AssertionError):raise ValueError(err) from None
    _board_check(scan.href,err)
    return scan.href


def _issued_heading(doc,title):
    check=_board_check
    clean=_discovery_clean
    expected=clean(title)
    # A page title in <head>, an image attribute or an attachment label is not a visible heading.
    headings=[clean(v) for v in doc.titles if re.search(_municipal_topic,clean(v),re.I) and
              (re.search(_municipal_kind,clean(v)) or re.search(_issued_exclude,clean(v)))]
    if not headings:
        body=''.join(doc.parts)
        # Some templates use an unclassified block for the title.
        headings=[expected for v in body.splitlines() if clean(v)==expected]
        captions=sum(clean(v)==expected for _,_,_,label,_ in doc.links for v in label.splitlines())
        headings=headings[captions:]
    check(headings==[expected],'CITY_TITLE 未见与已核标题一致的唯一可见标题')
    return True


def _issued_link(raw,page,title):
    """Re-locate the href from the original page. Never print, persist or accept its query as input."""
    from urllib.parse import unquote
    check=_board_check
    check(type(page) is str and re.fullmatch(_issued_page_re,page),'CITY_HOST 仅限交通局低空政策栏目原始详情')
    check(type(raw) is bytes and 0<len(raw)<=4*1024**2,'CITY_SIZE 详情响应缺失或过大')
    check(type(title) is str and len(title)<=640 and _municipal_safe(title),'CITY_TITLE 缺已核准的本级标题')
    clean=_discovery_clean
    expected=clean(title)
    code=_municipal_title(expected)
    check(not code and '绍兴市' in expected and not re.search(_issued_exclude,expected),
          (code or 'CITY_TYPE')+' 非绍兴市本级独立正式政策')
    doc=_municipal_parse(raw,page)
    _issued_heading(doc,expected)
    body=''.join(doc.parts)
    check(not _discovery_sensitive(body) and not re.search(
        r'仅限内部|内部使用|禁止公开|不得转载|涉密|私密|征求意见稿|送审稿|草案|拟稿|讨论稿|'
        r'(?:发布单位|发文机关|制发机关|发布机构|信息来源|来源)[:：]?[^:：]{0,18}(?:上虞|越城|柯桥|诸暨|嵊州|新昌|区政府|县政府)',
        clean(body)),'CITY_TYPE 详情含受限信息、非正式件或非本级来源')
    err='CITY_LINK 仅限原页唯一可见、同源且无歧义的公开 PDF'
    href=_issued_anchor(raw)
    matches=[row for row in doc.links if row[0]=='a' and row[2]==href]
    check(len(matches)==1,err)
    _,link,_,label,_=matches[0]
    check(clean(label) and len(label)<=640 and _municipal_safe(label) and not re.search(_issued_exclude,clean(label)),err)
    try:
        if href.startswith((_opaque_path+'?',_opaque_site+_opaque_path+'?')):
            # Reuse 37C's exact locator and filename validation, including literal UTF-8 spaces.
            target=_opaque_link(raw)
            name=unquote(target.split('&fileName=',1)[1],errors='strict')
        else:
            check(link and link.startswith(_opaque_site+'/') and '?' not in link and
                  link.lower().endswith('.pdf') and _policy_url(link)==_real_url(link)==link and
                  href in (link,link[len(_opaque_site):]),err)
            target=link
            name=unquote(urlsplit(link).path.rsplit('/',1)[-1],errors='strict')
        check(not _discovery_sensitive(name) and not re.search(_issued_exclude,clean(name)),err)
        return target
    except (ValueError,IndexError):raise ValueError(err) from None


def _issued_fetch(raw,page,title,dest):
    """Called only after the caller claims its one-shot ticket. Persist verified transport bytes only."""
    url=_issued_link(raw,page,title)
    path=Path(dest)
    err='须使用私有目录中的全新本地文件'
    _board_check(path.name and not path.name.endswith((' ','.')) and
                 not re.search(r'[:\x00-\x1f]',path.name) and
                 not re.fullmatch(r'(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?',path.name),err)
    path=_collect_path(path)
    _board_check(path.parent.is_dir() and not path.exists(),err)
    receipt,data=_opaque_read(url)
    note={key:receipt[key] for key in ('HTTP','状态','类型','发起时间','Retry-After','等待值异常') if key in receipt}
    note.update(响应字节=0,摘要='')
    if note['状态']=='HTTP':
        if note['HTTP']==408:note['状态']='TIMEOUT'
        if note['HTTP'] in (404,410):note['状态']='MISSING'
    if note['状态']=='OK':
        if len(data)>24*1024**2:note['状态']='LIMIT'
        else:
            try:
                note['摘要']=_real_store(path,data)
                note['响应字节']=len(data)
            except (ValueError,OSError):note['状态']='STORAGE'
    note['读取时间']=_board_time().isoformat()
    return note
