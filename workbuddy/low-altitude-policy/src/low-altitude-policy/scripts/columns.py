# Offline replay of a public column tree. Source and bundled batch.py share the evidence reader.
def _columns_parser(sub):
    cmd=sub.add_parser('columns',help='按保存的浏览器 DOM 逐栏目核对边界、条目和附件')
    modes=cmd.add_subparsers(dest='columns_action',required=True)
    modes.add_parser('selftest')
    review=modes.add_parser('review')
    review.add_argument('manifest',type=Path)
    for mode in (review,modes.add_parser('demo')):
        mode.add_argument('--out',type=Path,required=True)


def _columns_need(ok,msg='栏目证据格式不符'):
    if not ok:raise ValueError(msg)


def _columns_url(text,base='',column=False,viewer=False):
    """Normalise only for local joins. No URL, query, HTML or exception text in exports."""
    from urllib.parse import parse_qsl,urljoin,unquote,urlencode
    try:
        if (not isinstance(text,str) or not 0<len(text)<=2048 or text.startswith('#')
                or re.search(r'[\s\\\x00-\x1f]|%(?![0-9a-fA-F]{2})',text)):return ''
        link=urlsplit(urljoin(base,text))
        if link.scheme!='https' or not re.fullmatch(_GUIDE_DOMAIN,link.netloc):return ''
        path=unquote(link.path or '/',errors='strict')
        if re.search(r'[\x00-\x1f\\?#]|//|(?:^|/)\.\.?(?:$|/)',path) or re.search('%2f',link.path,re.I):return ''
        query=parse_qsl(link.query,keep_blank_values=True,max_num_fields=24,errors='strict')
        if len(set(k.lower() for k,v in query))!=len(query):return ''
        if any(re.search('token|secret|auth|session|passw|ticket|signature|cookie|api.?key',k,re.I) for k,v in query):return ''
        if viewer and re.search(r'/(?:pdf)?viewer\.html?$',path,re.I):
            candidates=[v for k,v in query if k.lower() in {'file','url','pdfurl'}]
            if len(candidates)!=1 or len(query)!=1:return ''
            return _columns_url(candidates[0],text if not base else urljoin(base,text))
        if column:
            query=[(k,v) for k,v in query if k.lower() not in {'p','page','pageno','pageindex','currentpage','pagenum','start','offset'}]
            path=re.sub(r'/index(?:_\d+)?\.s?html?$','/',path,flags=re.I)
        return link._replace(fragment='',path=path,query=urlencode(sorted(query))).geturl()
    except (ValueError,UnicodeError):return ''


def _columns_date(text):
    values=re.findall(r'(?<!\d)((?:19|20)\d\d)[./年-](\d\d?)[./月-](\d\d?)(?!\d)',text)
    if len(values)==1:
        try:return date(*map(int,values[0])).isoformat()
        except ValueError:pass
    return ''


def _columns_parse(raw,base,anchor,kind):
    from html.parser import HTMLParser
    try:html=raw.decode('utf-8-sig')
    except UnicodeDecodeError:html=raw.decode('gb18030')
    _columns_need('\0' not in html)
    class ColumnDOM(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack=[]
            self.text=[]
            self.links=[]
            self.matches=0
            self.selected=[]
            self.nav=False
            self.article=False
            self.next=[]
            self.has_next_label=False
            self.bad=set()
            self.files=set()
            self.turn=set()
            self.incomplete=False

        def handle_starttag(self,tag,attrs):
            a={k:v or '' for k,v in attrs}
            if tag=='base' or (tag=='meta' and a.get('http-equiv','').lower()=='refresh'):
                self.bad.add('重定向或基址待核')
            if tag=='meta' and a.get('name','').lower() in ('articletitle','articleid') and a.get('content'):
                self.article=True
            _columns_need(len(self.stack)<256)
            hidden=bool(self.stack and self.stack[-1][1]) or tag in ('head','script','style','template','noscript') or (
                'hidden' in a or a.get('aria-hidden')=='true' or re.search(r'display\s*:\s*none|visibility\s*:\s*hidden',a.get('style',''),re.I))
            hit=a.get('id')==anchor if anchor else tag=='body'
            selected=hit or bool(self.stack and self.stack[-1][2])
            if hit and not hidden:self.matches+=1
            if not hidden:
                if selected and len(a)!=len(attrs):self.bad.add('DOM 属性重复')
                if tag=='article' or a.get('id','').lower() in ('zoom','articlecontent','artcontent'):self.article=True
                if a.get('aria-busy')=='true' or 'data-next-page' in a or 'data-has-more' in a and a['data-has-more'].lower()!='false':
                    self.bad.add('动态加载未完成')
                if a.get('aria-current')=='page' or re.search(r'pagination|laypage|pagebar|pager|jpage|paging',a.get('class','')+' '+a.get('id',''),re.I):
                    self.nav=True
                if selected and tag in ('iframe','embed','object'):
                    target=_columns_url(a.get('data') or a.get('src'),base,viewer=True)
                    if target and re.search(r'\.pdf(?:\?|$)|download|downfile',target,re.I):
                        self.files.add(target)
                    else:self.incomplete=True
                if tag in ('li','p','tr','div','article','br'):self.text.append(' ')
            if tag not in ('br','hr','img','base','area','input','meta','link','source','track','embed','param','wbr','col'):
                self.stack.append((tag,hidden,selected,len(self.text),a,len(self.links)))

        def handle_data(self,text):
            if self.stack and not self.stack[-1][1]:
                self.text.append(text)
                if self.stack[-1][2] and not any(x[0] in {'a','option','button'} for x in self.stack):self.selected.append(text)

        def handle_endtag(self,tag):
            if not self.stack:return
            index=next((k for k in range(len(self.stack)-1,-1,-1) if self.stack[k][0]==tag),None)
            if index is None:return
            if index!=len(self.stack)-1 and self.stack[index][2]:self.bad.add('DOM 标签未闭合')
            _,hidden,selected,start,a,offset=self.stack[index]
            del self.stack[index:]
            if hidden:return
            if tag in ('li','tr','p','div','article'):
                if selected and len(self.links)==offset+1 and tag in ('li','tr','p'):
                    self.links[offset][1]=_columns_date(''.join(self.text[start:]))
                self.text.append(' ')
            if tag not in ('a','button','option','span') and a.get('aria-current')!='page':return
            label=''.join(self.text[start:]).strip() or a.get('aria-label') or a.get('title','')
            if a.get('aria-current')=='page' and re.fullmatch(r'[0-9]{1,5}',label):self.turn.add(int(label))
            if tag=='span' and not (a.get('onclick') or a.get('role')=='button'):return
            raw=a.get('href') or a.get('data-url') or a.get('data-href') or a.get('value','')
            href=_columns_url(raw.strip(),base,viewer=True)
            disabled='disabled' in a or a.get('aria-disabled')=='true' or re.search(r'\bdisabled\b',a.get('class',''),re.I)
            if 'next' in a.get('rel','').lower().split() or re.fullmatch(r'(?:下一页|下页|下一頁|next|[>›»]+)[>›»\s]*',label,re.I):
                self.nav=True
                self.has_next_label=True
                if not disabled:self.next.append(href)
                return
            if re.fullmatch(r'首页|末页|上页|上一页|尾页|[<‹«]+|\d{1,5}',label):
                self.nav=True
                return
            if not selected:return
            download=('download' in a or re.search(r'\.((?:pdf|ofd|docx?|xlsx?|pptx?|zip|rar|7z|csv|wps|png|jpg))(?:$|\?)|download|downfile|/attach/',href,re.I)
                      or re.search('下载|^附件',label))
            if download:
                if href:self.files.add(href)
                else:self.incomplete=True
            self.text.append(' ')
            if kind=='单篇':
                if re.search(r'查看全文|阅读全文|更多内容|下一部分',label):self.bad.add('单篇展开状态待核')
                return
            if not href or href==base or not label or label in ('更多','更多…','更多>>'):self.bad.add('条目链接或名称待核')
            else:
                _columns_need(len(self.links)<5000)
                self.links.append([href,''])

    doc=ColumnDOM()
    doc.feed(html)
    doc.close()
    text=''.join(doc.text)
    selected=' '.join(doc.selected)
    if doc.matches!=1 or doc.stack or not re.search(r'</(?:body|html)\s*>',html,re.I):doc.bad.add('核对完整 DOM 与唯一容器')
    if re.search(r'\blocation(?:\.href)?\s*=\s*["\x27]|\blocation\.(?:assign|replace)\(',html):doc.bad.add('重定向或基址待核')
    if not doc.has_next_label and re.search(r'下一页|下一頁|下页',text):doc.bad.add('下一页控件待核')
    if re.search(r'点击加载|加载更多|正在加载|加载中|正在请求|展开更多|上拉加载|load more|loading\.\.\.',text,re.I):
        doc.bad.add('动态加载未完成')
    if re.search(r'访问受限|访问拒绝|请求被拦截|请完成验证|请输入验证码|403 Forbidden|Access Denied',text,re.I):doc.bad.add('访问受限')
    if kind=='单篇' and (not doc.article or not (selected.strip() or doc.files)):doc.bad.add('单篇正文待核')
    if kind!='单篇' and doc.article:doc.bad.add('落地页疑似单篇')
    if re.search(r'附件\s*[:：一二三四五六七八九十0-9]',text) and not doc.files:doc.incomplete=True
    doc.turn.update(int(x) for x in re.findall(r'第\s*(\d{1,6})\s*页',text))
    doc.pages={int(x) for x in re.findall(r'共\s*(\d{1,6})\s*页',text)}
    for now,end in re.findall(r'(?<![\d/-])(\d{1,6})\s*/\s*(\d{1,6})\s*页',text):
        doc.turn.add(int(now))
        doc.pages.add(int(end))
    doc.counts={int(x) for x in re.findall(r'(?:共|总计|合计)\s*(\d{1,8})\s*(?:条|项|篇|个栏目)',selected)}
    return doc


def _columns_blob(root,row,limit):
    _columns_need(isinstance(row,dict))
    path=row.get('路径')
    _evidence_snapshot(root,path,hash_bytes=False)
    path=root/path.replace('\\','/')
    with path.open('rb') as f:raw=f.read(limit+1)
    _columns_need(0<len(raw)<=limit and hashlib.sha256(raw).hexdigest()==row.get('摘要值'))
    if '大小' in row:_columns_need(type(row['大小']) is int and row['大小']==len(raw))
    return raw


def _columns_stamp(row,end):
    from datetime import timedelta
    stamp=datetime.fromisoformat(row.get('读取时间',''))
    _columns_need(stamp.utcoffset() is not None and stamp.astimezone(timezone(timedelta(hours=8))).date()>=end)
    return stamp


def _columns_total(root,ref,base,end):
    """A separate public response may corroborate a rendered single-page list with no counter."""
    def get(data,path):
        for key in path.split('.'):data=data[key]
        return data
    url=_columns_url(ref.get('网址'))
    _columns_need(url and url!=base and urlsplit(url).netloc==urlsplit(base).netloc)
    _columns_stamp(ref,end)
    raw=_columns_blob(root,ref,8*1024**2)
    def unique(pairs):
        _columns_need(len(dict(pairs))==len(pairs))
        return dict(pairs)
    data=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique)
    total=get(data,ref['总数字段'])
    rows=get(data,ref['列表字段'])
    _columns_need(type(total) is int and isinstance(rows,list) and len(rows)==total>0)
    links=[_columns_url(get(r,ref['网址字段']),base) for r in rows]
    _columns_need(all(links) and len(set(links))==total)
    return links


def _columns_check(root,node,start,end,cache,issues):
    uid=node['编号']
    base=_columns_url(node['栏目'])
    kind=node['类型']
    pages=node.get('页面',[])
    _columns_need(isinstance(pages,list) and len(pages)<=300,'每栏目最多 300 页')
    def gap(why,seq=0,key=''):
        issues.append(dict(编号=uid,页码=seq,对象号=digest(key) if key else '',下一步=why))
    mark=len(issues)
    docs=[]
    seen=set()
    items={}
    files={}
    counts=set()
    turns=set()
    evidence=[]
    last=None
    hints=False
    for seq,row in enumerate(pages,1):
        try:
            url=_columns_url(row.get('网址'))
            _columns_need(url and (url==base if seq==1 else _columns_url(url,column=True)==_columns_url(base,column=True)))
            _columns_need(type(row['页码']) is int and row['页码']==seq)
            stamp=_columns_stamp(row,end)
            _columns_need(last is None or stamp>last)
            last=stamp
            raw=_columns_blob(root,row,8*1024**2)
            doc=_columns_parse(raw,url,node.get('容器ID',''),kind)
        except (ValueError,KeyError,AttributeError,IndexError,TypeError,OSError,OverflowError,AssertionError):
            gap('重核页面、页序、时点、网址与 DOM 摘要',seq)
            continue
        cache['bytes']+=len(raw)
        _columns_need(cache['bytes']<=128*1024**2,'本清单 HTML 超过 128 MiB，请拆分')
        if row['摘要值'] in seen:gap('排除页面字节重复',seq)
        seen.add(row['摘要值'])
        evidence.append(dict(页码=seq,摘要值=row['摘要值'],读取时间=stamp.isoformat(),记录数=len(doc.links),
                             可见页码=sorted(doc.turn),总页数=sorted(doc.pages),可见总量=sorted(doc.counts),下一页控件=bool(doc.next)))
        for problem in sorted(doc.bad):gap(problem,seq)
        if docs and any(t and t!=url for t in docs[-1].next):gap('上一页指向与本页不符',seq)
        if seq<len(pages) and not doc.next:gap('中间页缺下一页控件',seq)
        if kind!='单篇' and not doc.links:gap('条目为空，核动态壳、访问条件及零结果凭据',seq)
        counts.update(doc.counts)
        turns.update(doc.pages)
        for href,day in doc.links:
            if href in items:gap('复核置顶或跨页重复条目',seq,href)
            items[href]=(day,seq)
        for href in doc.files:files.setdefault(href,set()).add(url)
        hints|=doc.incomplete
        docs.append(doc)
    if kind=='单篇':items[base]=('',1)
    if not docs:gap('缺少可核页面')
    days=[x[0] for x in items.values()]
    if len(counts)>1:gap('页面总量不一致')
    paged=len(docs)>1 or any(d.nav or d.turn or d.pages or d.next for d in docs)
    if '总量凭证' in node and (kind=='单篇' or paged):gap('总量凭证仅用于无分页列表或聚合页')
    edge=''
    if docs and kind=='单篇':
        if len(docs)!=1 or docs[0].nav or docs[0].turn or docs[0].pages or docs[0].next:gap('核单篇分段和翻页')
        else:edge='单篇落地'
    elif docs and paged:
        if len(turns)!=1 or any(d.turn!={i} or d.pages!=turns for i,d in enumerate(docs,1)):
            gap('补连续的当前页与稳定总页数')
        elif max(turns)==len(docs) and not docs[-1].next:
            edge='页数边界'
        elif (kind=='列表' and max(turns)>len(docs) and docs[-1].next and days and all(days)
              and days==sorted(days,reverse=True) and days[-1]<start.isoformat()):
            edge='时间边界'
        else:gap('补末页或逐条降序跨过起始日的证据')
    elif docs:
        if '总量凭证' in node:
            try:
                links=_columns_total(root,node['总量凭证'],base,end)
                _columns_need(links==list(items))
                edge='单页响应互证'
            except (ValueError,KeyError,AttributeError,TypeError,OSError,OverflowError):
                gap('核同站原始响应总数与全部条目顺序')
        elif counts=={len(items)}:edge='单页总数互证'
        else:gap('无分页控件，补可见总数或同站原始响应')
    if counts and (min(counts)<len(items) or (edge=='时间边界' and min(counts)<=len(items)) or
                   (kind!='单篇' and edge!='时间边界' and counts!={len(items)})):
        gap('核对可见总量与实际唯一条数')
    if len(issues)>mark:edge=''
    decisions={}
    locations=set()
    verified_files={}
    for key,field in [('条目','网址'),('附件','链接')]:
        supplied=node.get(key,[])
        _columns_need(isinstance(supplied,list) and all(isinstance(r,dict) for r in supplied),'条目或附件须为记录数组')
        allowed=files if key=='附件' else {} if kind=='聚合' else items
        resolved={}
        for row in supplied:
            href=_columns_url(row.get(field),base)
            if href not in allowed or href in resolved:
                gap(key+'去重或核实来源',0,href)
                continue
            resolved[href]=row
        for href in sorted(allowed):
            row=resolved.get(href,{})
            seq=0 if key=='附件' else items[href][1]
            try:
                _columns_need(type(row.get('大小')) is int and row['大小']>0 and present(row.get('定位')))
                if key=='附件':
                    if '来源页' in row:_columns_need(_columns_url(row['来源页']) in files[href])
                    ext=Path(row['路径']).suffix.lower()
                    expected=Path(urlsplit(href).path).suffix.lower()
                    _columns_need(ext in {'.pdf','.doc','.docx','.xls','.xlsx','.ppt','.pptx','.ofd','.zip','.rar','.7z','.jpg','.jpeg','.png','.csv','.wps'})
                    if expected in {'.pdf','.docx','.xlsx','.pptx','.ofd','.zip'}:_columns_need(expected==ext)
                    _columns_need(not evidence_issues(root,row,'附件'))
                    verified_files[href]=row['摘要值']
                else:
                    _columns_need(row.get('去向')=='已归集' or row.get('去向')=='有据排除' and present(row.get('理由')))
                    _columns_need(not evidence_issues(root,dict(row,原件路径=row.get('路径')),'文件版本'))
                    position=(row['摘要值'],row['定位'].strip())
                    _columns_need(position not in locations)
                    locations.add(position)
                    decisions[href]=(row['去向'],row['摘要值'])
            except (AttributeError,TypeError,ValueError,OSError):
                gap('补附件原件、定位、可读性与完整性' if key=='附件' else '补条目去向与可核证据',seq,href)
    if hints:gap('核嵌入查看器、内嵌附件或未解析的下载链接')
    if type(node.get('应取附件数')) is not int or node['应取附件数']!=len(files):gap('逐件核对附件清单及应取数')
    result=dict(编号=uid,类型=kind,栏目号=digest(base),边界候选=edge or '未证明',实测页数=len(docs),
                记录数=len(items),已处置数=len(decisions),发现附件数=len(files),本栏核对通过=len(issues)==mark,
                页面凭据=evidence,附件核对=[dict(对象号=digest(u),凭据摘要=verified_files.get(u,'')) for u in sorted(files)],
                条目核对=[dict(对象号=digest(href),页码=n,日期=day,
                    去向=decisions.get(href,('子栏目' if kind=='聚合' else '待核',))[0],
                    凭据摘要=decisions.get(href,('',''))[1]) for href,(day,n) in items.items()])
    return result,list(items) if kind=='聚合' else []


def _columns_review(path):
    root=path.parent
    _columns_need(_guard_path(path).stat().st_size<=16*1024**2,'栏目清单超限')
    pinned=file_facts(root,path.name)
    data=read(path)
    start,end=iso(data['开始']),iso(data['基准日'])
    _columns_need(start and end and start<=end,'起止日期不合规')
    nodes=data['栏目树']
    _columns_need(isinstance(nodes,list) and 1<=len(nodes)<=500,'栏目树应含 1 至 500 个节点')
    urls={}
    tree={}
    mapping={}
    issues=[]
    cache={'bytes':0}
    for node in nodes:
        name=node['编号']
        url=_columns_url(node['栏目'])
        _columns_need(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,31}',name) and name not in tree
                      and url and url not in urls and node['类型'] in ('列表','聚合','单篇'),'重复或不合规的栏目编号、网址、类型')
        urls[url]=name
        tree[name],mapping[name]=_columns_check(root,node,start,end,cache,issues)
    first=data['根栏目']
    _columns_need(first in tree,'根栏目不存在')
    seen=set()
    def visit(name,depth):
        _columns_need(depth<32 and name not in seen,'栏目关系存在循环、重复父级或过深')
        seen.add(name)
        row=tree[name]
        row['子栏目']=[]
        okay=row['本栏核对通过']
        for href,line in zip(mapping[name],row['条目核对']):
            if href not in urls:
                line['去向']='缺子栏目'
                issues.append(dict(编号=name,页码=line['页码'],对象号=digest(href),下一步='补齐实际子栏目快照'))
                okay=False
            else:
                child=urls[href]
                row['子栏目'].append(child)
                child_ok=visit(child,depth+1)
                line['子栏目']=child
                line['去向']='子栏目核对通过' if child_ok else '子栏目待核'
                row['已处置数']+=int(child_ok)
                okay=child_ok and okay
        row['含子栏核对通过']=okay
        return okay
    ok=visit(first,0)
    for name in sorted(set(tree)-seen):
        issues.append(dict(编号=name,页码=0,对象号='',下一步='栏目未能从根入口抵达，核对聚合页与子栏目'))
        tree[name].update(含子栏核对通过=False,子栏目=[])
    _columns_need(file_facts(root,path.name)==pinned,'清单在核对期间变化')
    return dict(演练=data.get('演练') is True or any(urlsplit(u).hostname=='offline.example.gov.cn' for u in urls),清单摘要=pinned['摘要值'],根栏目=first,
                开始=start.isoformat(),基准日=end.isoformat(),栏目数=len(tree),含子栏通过数=sum(r['含子栏核对通过'] for r in tree.values()),
                全树核对通过=ok and not issues,补查数=len(issues),末页确认=False,允许自动结案=False,
                明细=list(tree.values()),补查队列=issues)


def _columns_demo(root):
    root.mkdir(parents=True,exist_ok=False)
    base='https://offline.example.gov.cn/'
    nodes=[]
    def html(name,body):
        (root/name).write_bytes(('<html><body><div id="focus">'+body+'</div></body></html>').encode())
        return file_facts(root,name)
    def node(key,address,kind):
        item=dict(编号=key,栏目=base+address,类型=kind,容器ID='focus',页面=[],条目=[],应取附件数=0,附件=[])
        nodes.append(item)
        return item
    def page(item,body):
        n=len(item['页面'])+1
        suffix='' if n==1 else '?page='+str(n)
        rec=dict(html(item['编号']+'-'+str(n)+'.html',body),页码=n,网址=item['栏目']+suffix,
                 读取时间=f'2026-12-31T10:00:{n:02d}+08:00')
        item['页面'].append(rec)
        return rec
    def link(i,day):
        address=f'{item["编号"]}-item{i}.html'
        title='虚构条目'+str(i)
        item['条目'].append(dict(html(address,'<article>'+title+'</article>'),网址=base+address,去向='已归集',定位='首段'))
        return f'<li><a href="{address}">{title}</a>{day}</li>'
    main=node('ROOT','main.html','聚合')
    children=['list.html','pages.html','dates.html','one.html','two.html','three.html','detail.html']
    page(main,'共7个栏目'+''.join(f'<a href="{u}">虚构子栏目{i}</a>' for i,u in enumerate(children,1)))
    for n,address in enumerate(children,1):
        item=node('C'+str(n),address,'列表' if n<4 else '单篇')
        if n==1:
            page(item,'共17条<ul>'+''.join(link(i,'2026-07-24') for i in range(1,18))+'</ul>')
        elif n in (2,3):
            page(item,f'第1页 共{n}页<ul>'+link(1,'2026-02-01')+'</ul><a href="?page=2">下一页</a>')
            page(item,f'第2页 共{n}页<ul>'+link(2,'2023-12-31')+'</ul>'+('<a href="?page=3">下一页</a>' if n==3 else ''))
        else:
            viewer='<iframe src="/viewer.html?file=%2Fagenda.pdf"></iframe>' if n==7 else ''
            row=page(item,f'<article>虚构单篇{n}{viewer}</article>')
            item['条目'].append(dict(row,去向='已归集',定位='首段'))
            item['应取附件数']=int(n==7)
    path=root/'清单.json'
    write(path,dict(演练=True,开始='2024-01-01',基准日='2026-12-31',根栏目='ROOT',栏目树=nodes))
    return path


def _columns_run(a):
    if a.columns_action=='selftest':
        with tempfile.TemporaryDirectory() as d:
            report=_columns_review(_columns_demo(Path(d)/'sample'))
            _columns_need(report['含子栏通过数']==6 and report['补查数']==1
                          and not report['允许自动结案'] and not report['全树核对通过']
                          and report['明细'][1]['已处置数']==17
                          and [x['边界候选'] for x in report['明细'][1:4]]==['单页总数互证','页数边界','时间边界']
                          and report['补查队列'][0]['编号']=='C7','栏目核验自检失败')
            return dict(栏目自检='通过',演练=True,允许自动结案=False)
    if a.columns_action=='demo':
        a.out.mkdir(parents=True,exist_ok=False)
        path=_columns_demo(a.out/'演练')
    else:
        path=a.manifest
        _columns_need(not a.out.resolve().is_relative_to(path.parent.resolve()),'输出须在输入清单目录之外')
    try:report=_columns_review(path)
    except (ValueError,AttributeError,TypeError,KeyError,RecursionError,OSError,OverflowError):
        raise ValueError('栏目清单异常，核对路径、格式、日期、栏目编号、关联关系与规模') from None
    if a.columns_action!='demo':a.out.mkdir(parents=True,exist_ok=False)
    write(a.out/'栏目核验.json',report)
    for name,key,fields in [('栏目明细','明细','编号 类型 栏目号 边界候选 实测页数 记录数 已处置数 发现附件数 本栏核对通过 含子栏核对通过 子栏目'),
                            ('补查队列','补查队列','编号 页码 对象号 下一步')]:
        cols=fields.split()
        _catalog_csv(a.out/(name+'.csv'),cols,(['、'.join(r[c]) if isinstance(r[c],list) else r[c] for c in cols] for r in report[key]))
    return {k:v for k,v in report.items() if k not in ('明细','补查队列')}
