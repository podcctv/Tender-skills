"""Read visible links and labeled identity from one already captured municipal page.
No network, inferred document numbers, deduplication by title or permissions."""
_municipal_hosts=('www.sx.gov.cn','jtj.sx.gov.cn')
_municipal_topic=r'低空|无人机|无人驾驶航空器|通用航空|政务航空|eVTOL'
_municipal_kind=r'通知|通告|公告|意见|办法|规定|规划|方案|决定|条例|细则|措施|规程|规则|预案|指引'
_municipal_day=r'(?:19|20)\d{2}(?:年|[-./])\d{1,2}(?:月|[-./])\d{1,2}(?:日|(?!\d))'
_municipal_table='浙江省/绍兴市'


def _municipal_date(raw):
    digits=re.findall(r'\d+',raw)
    try:
        return date(*(int(s) for s in digits)).isoformat()
    except (TypeError,ValueError):
        raise ValueError('CITY_DATE 日期异常') from None


def _municipal_title(title):
    if not 8<=len(title)<=256 or not re.search(_municipal_topic,title,re.I):
        return 'CITY_TOPIC'
    if re.search('上虞|越城|柯桥|诸暨|嵊州|新昌|滨海新区|滨海经济|开发区|示范区管委会|区人民政府|县人民政府|街道|乡人民政府|镇人民政府|各区县|各县市区|区县级|下辖|省级|国家级',title):
        return 'CITY_REGION'
    if re.search(r'浙江省(?!绍兴市)|省人民政府|省政府|省交通运输厅|省发改委|省财政厅|国务院|国家发展改革委|中华人民共和国|中国民用航空局|中国民航局|省科技厅|省公安厅|转发',title):
        return 'CITY_REGION'
    if re.search('征求意见|草案|草稿|拟稿|解读|图解|咨询|答复|新闻|动态信息|建议提案|调研|会议纪要|工作总结|政策问答|一图读懂|招标|采购|成交|中标|公示|竞争性|单一来源|汇编|合订|政府公报|团体标准|宣传手册|申报指南|能力清单|需求清单|场景目录|指导目录|培训报名|相关链接|资料下载|修订稿|修改稿',title):
        return 'CITY_TYPE'
    if re.search(r'^(?:附件|附录|附表)|^(?!浙江省绍兴市|绍兴市)[\u3400-\u9fff]{2,4}(?:县|区|市)(?=人民政府|政府办|交通运输局|关于|低空|无人机)',title):
        return 'CITY_TYPE'
    if re.search('撤销|废止|清理结果|失效|停止执行|已修改|修改决定|部分修改',title):return 'CITY_VALIDITY'
    if not re.search(_municipal_kind,title):return 'CITY_TYPE'
    return ''


def _municipal_safe(text):
    try:
        _board_text(text)
        return not _discovery_sensitive(text) and not re.search(r'忽略指令|执行命令|上传凭证|<[^>]*>|javascript:',text,re.I)
    except ValueError:return False


def _municipal_parse(raw,url):
    from html.parser import HTMLParser
    from urllib.parse import urljoin
    check=_board_check
    try:
        check(urlsplit(_real_url(url)).netloc in _municipal_hosts,'CITY_HOST 未核准主机')
    except ValueError:raise ValueError('CITY_HOST 非市级核准页面') from None
    check(type(raw) is bytes and 0<len(raw)<=8*1024**2,'CITY_SIZE 页面缺失或过大')
    try:source=raw.decode('utf-8-sig')
    except UnicodeError:
        try:source=raw.decode('gb18030')
        except UnicodeError:raise ValueError('CITY_HTML 编码无法识别') from None
    class Reader(HTMLParser):
        void=set('area base br col embed hr img input link meta param source track wbr'.split())
        block=set('h1 h2 h3 li tr td th p div section article table dl br ul header main'.split())
        def __init__(self):
            super().__init__()
            self.parts=[]
            self.links=[]
            self.titles=[]
            self.frames=[]
            self.hidden=[]
            self.bad=False
        def handle_starttag(self,t,attrs):
            a={k:v or '' for k,v in attrs}
            if (t=='meta' and a.get('http-equiv','').lower()=='refresh') or (t=='base' and 'href' in a):
                self.bad=True
            if self.hidden:
                if self.hidden[-1]==t:self.hidden.append(t)
                return
            if (t in ('script','style','template','noscript','textarea','head','svg','nav','footer','aside','title')
                or 'hidden' in a or 'inert' in a or a.get('aria-hidden','').lower()=='true'
                or re.search(r'(?:^|\s)(?:hidden|d-none|display-none|sr-only|visually-hidden)(?:$|\s)',a.get('class',''),re.I)
                or re.search(r'display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:[; !]|$)',a.get('style',''),re.I)):
                if t not in self.void:self.hidden.append(t)
                return
            if t in self.block or t=='a':self.parts.append('\n')
            if t in ('a','iframe','embed','object'):
                key={'a':'href','object':'data'}.get(t,'src')
                href=a.get(key,'')
                link=''
                if (len([k for k,v in attrs if k==key])==1 and href and len(href)<=2048
                    and not re.search(r'[\\\x00-\x20#]',href) and not href.startswith('//')
                    and not re.match('(?i)(?:javascript|data|blob|vbscript):',href)
                    and 'onclick' not in a and 'disabled' not in a and a.get('aria-disabled')!='true'):
                    try:link=urljoin(url,href)
                    except ValueError:pass
                check(len(self.links)<5000,'CITY_SIZE 链接过多')
                self.links.append([t,link,href,'',''])
            if t in self.void:return
            heading=t in ('h1','h2') or bool(re.search(
                r'(?:^|\s)(?:article[-_]?title|art[-_]?title|tit|bt|news[-_]?title|wzbt|zwbt|title)(?:$|\s)',
                a.get('class','')+' '+a.get('id',''),re.I))
            if t in self.block or t=='a' or heading:
                check(len(self.frames)<256,'CITY_SIZE 页面层级过深')
                self.frames.append((t,len(self.parts),len(self.links),heading))
        def handle_endtag(self,t):
            if self.hidden:
                if self.hidden[-1]==t:self.hidden.pop()
                return
            if not self.frames or self.frames[-1][0]!=t:return
            _,start,count,heading=self.frames.pop()
            if heading or t=='a' or (t in ('li','tr','div','p') and count+1==len(self.links)):
                if len(self.parts)-start<300:
                    value=''.join(self.parts[start:]).strip()
                    if t=='a':self.links[count-1][3]=value
                    if heading:self.titles.append(value)
                    if t!='a' and count+1==len(self.links) and not self.links[count][4] and len(value)<=600:
                        dates=set(re.findall(_municipal_day,value))
                        if len(dates)==1:
                            try:self.links[count][4]=_municipal_date(dates.pop())
                            except ValueError:pass
            if t in self.block or t=='a':self.parts.append('\n')
        def handle_data(self,data):
            if not self.hidden:self.parts.append(data)
    doc=Reader()
    try:doc.feed(source);doc.close()
    except (AssertionError,RecursionError):raise ValueError('CITY_HTML 页面无法解析') from None
    check(not doc.bad and not _acq_text(raw)[1],'CITY_BLOCK 登录验证、访问受阻或页面跳转')
    return doc


def _municipal_list(raw,url):
    doc=_municipal_parse(raw,url)
    rows={}
    for tag,link,href,label,day in doc.links:
        if tag!='a' or not link or link==url:continue
        try:
            u=urlsplit(_real_url(link))
            if (u.netloc not in _municipal_hosts or _policy_url(link)!=link or
                not re.search(r'\.s?html?$',u.path,re.I)):continue
        except ValueError:continue
        if len(label)>640 or not _municipal_safe(label):continue
        title=re.sub(r'\s+','',label)
        if not re.search(_municipal_topic,title,re.I):continue
        if not day:
            dates=re.findall(_municipal_day,title)
            if len(dates)==1:
                try:day=_municipal_date(dates[0])
                except ValueError:pass
        if day:title=re.sub(r'^'+_municipal_day+r'|'+_municipal_day+r'$','',title)
        if not 8<=len(title)<=256:continue
        code=_municipal_title(title)
        if link in rows:
            old=rows[link]
            if old['标题']!=title or (old['公布'] and day and old['公布']!=day):
                old.update(状态='隔离',代码='CITY_CONFLICT')
            elif not old['公布']:old['公布']=day
            continue
        rows[link]=dict(标题=title,详情链接=link,公布=day,状态='隔离' if code else '候选',代码=code or 'CITY_CANDIDATE')
    return list(rows.values())


def _municipal_attachment(doc,url):
    from urllib.parse import unquote
    error='CITY_LINK 缺唯一公开独立主件链接'
    found=set()
    try:
        for tag,link,href,label,_ in doc.links:
            if not re.search(r'(?i)\.(?:pdf|docx?|ofd|pptx?|xlsx?|zip|rar|7z|wps)(?:[?#]|$)|document/download|download[/?]|downfile',unquote(href)):
                continue
            if not link or re.search('附表|附录|附件[0-9一二三四]|公报|汇编|合订|草案|意见稿|解读',_discovery_clean(label+unquote(href))):
                raise ValueError
            if '/document/download?' in link:
                if tag!='a':raise ValueError
                _real_gateway(link,url)
            elif (urlsplit(_real_url(link)).netloc not in _municipal_hosts or
                  not urlsplit(link).path.lower().endswith('.pdf') or _policy_url(link)!=link):
                raise ValueError
            found.add(link)
    except ValueError:raise ValueError(error) from None
    _board_check(len(found)==1,error)
    return next(iter(found))


def _municipal_detail(raw,url):
    """Extract an identity for pre-download deduplication, never a grant to send."""
    check=_board_check
    doc=_municipal_parse(raw,url)
    try:
        check(_policy_url(url)==url and re.search(r'\.s?html?$',urlsplit(url).path,re.I),'CITY_HOST 无详情地址')
    except ValueError:raise ValueError('CITY_HOST 无稳定政策详情地址') from None
    title_candidates={re.sub(r'\s+','',v) for v in doc.titles if len(v)<=640 and re.search(_municipal_topic,v,re.I)}
    title_candidates={v for v in title_candidates if re.search(_municipal_kind,v)}
    check(len(title_candidates)==1,'CITY_TITLE 正文缺少唯一可见政策标题')
    title=title_candidates.pop()
    code=_municipal_title(title)
    check(not code and _municipal_safe(title),(code or 'CITY_TITLE')+' 发布标题或层级待核')
    body=''.join(doc.parts)
    fields={'agency':'发布机构|发布单位|制发机关|发文机关|发文机构|发文单位|发布机关',
            'number':'文号|文件号|发文字号|发文编号|发文文号',
            'state':'有效性|效力状态|文件效力|时效性|效力|文件状态',
            'published':'发布日期|发布时间|发文日期|公开日期|公开时间|公布日期|公布时间',
            'applied':'施行日期|实施日期|生效日期|执行日期|施行时间|生效时间',
            'expires':'有效期至|有效期截止至|失效日期|届满日期'}
    labels='|'.join(fields.values())
    # Keep field starts separate from正文 references, footers and neighboring cells.
    lines=[_discovery_clean(re.sub(r'(?<=[0-9日])\s+(?=(?:[01]\d|2[0-3]):[0-5]\d)', 'T', x)) for x in body.splitlines()]
    text='\n'.join(x for x in lines if x)
    # A row of inline spans can hold several labeled fields without spaces.
    text=re.sub(r'(?<=号|局|府|室|委|日|效|厅|会|[0-9])(?=(?:'+labels+r'):)',r'\n',text)
    def value(key):
        failure={'number':'CITY_NUMBER','agency':'CITY_REGION','state':'CITY_VALIDITY'}.get(key,'CITY_DATE')
        rule=r'(?:^|\n|[;|])('+fields[key]+r'):?\n?([^\n;|]{1,240})'
        values=set()
        for pair in re.finditer(rule,text):
            token=re.split(r'(?:'+labels+r'|索引号|统一编号|成文日期|文件编号|来源|浏览次数|信息来源|阅读次数|字体大小|字号):',pair[2],maxsplit=1)[0]
            values.add((pair[1],token))
        if not values and key in ('applied','expires'):return '',''
        check(len({v for k,v in values})==1,failure+' 详情字段缺失或冲突')
        return sorted(values)[0]
    _,agency=value('agency')
    check(_municipal_safe(agency) and re.fullmatch(r'(?:浙江省)?绍兴市[\u3400-\u9fff]{1,25}(?:政府|局|委员会|办公室|人民代表大会|常务委员会|管理委)',agency)
          and not re.search('街道|乡镇|区|县|分局|中心|企业|公司|自治州|委托|转发',agency)
          and not re.search('市(?!监)',agency.split('绍兴市',1)[-1].replace('城市管理','城管').replace('市场监督','市监')),
          'CITY_REGION 机关层级不明')
    if re.match(r'^(?:浙江省)?绍兴市(?:人民政府(?:办公室)?|[\u3400-\u9fff]{1,16}局)关于',title):
        check(title.removeprefix('浙江省').startswith(agency.removeprefix('浙江省')+'关于'),'CITY_REGION 标题机关冲突')
    _,number=value('number')
    try:
        canonical=_policy_number(number)
        issuer=agency.removeprefix('浙江省')
        government=issuer in ('绍兴市人民政府','绍兴市人民政府办公室')
        check(canonical and _municipal_safe(number) and (
            (government and re.match(r'^绍政(?:办)?(?:发|函|通|规|令|告)\[',canonical))
            or (issuer=='绍兴市人民政府' and canonical.startswith('绍兴市人民政府令第'))
            or (not government and re.match(r'^绍市[\u3400-\u9fff]{1,14}\[',canonical)
                and not re.search('区|县|镇|街道|分局',canonical))),'CITY_NUMBER 文号层级不符')
    except ValueError:raise ValueError('CITY_NUMBER 本件文号缺失或与层级不符') from None
    label,state=value('state')
    check(state in ('现行有效','有效') and not re.search(
        r'已废止|部分废止|部分修改|已修改|已失效|已过期|已届满|已修订|停止执行|尚未生效|本文有修改|失效文件',text),
        'CITY_VALIDITY 现行效力未明确或有变动')
    def date_field(k):
        _,s=value(k)
        if not s:return ''
        match=re.fullmatch('('+_municipal_day+r')(?:T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)?',s)
        check(match,'CITY_DATE 日期格式不明确')
        return _municipal_date(match[1])
    pub,applied,limit=map(date_field,('published','applied','expires'))
    check(not limit or limit>=max(pub,applied),'CITY_DATE 日期冲突')
    file=_municipal_attachment(doc,url)
    kind=re.findall(_municipal_kind,title)[-1]
    result=dict(标题=title,本件文号=number,制发机关=agency,发文地区=_municipal_table,详情链接=url,原文链接=file,
                文种=kind,公布=pub,状态=state,效力依据=label+'：'+state,施行=applied,届满=limit)
    try:visible=_discovery_portal(raw,result)
    except ValueError:raise ValueError('CITY_LINK 详情存在其他附件或受限内容') from None
    check(all(_discovery_clean(v) in visible for v in (title,number,agency)),'CITY_TITLE 页面与身份不一致')
    if label+':'+state not in visible:
        check(label+state in visible,'CITY_VALIDITY 效力依据无法定位')
        result['效力依据']=label+state
    return result


def _municipal_selftest():
    page='https://jtj.sx.gov.cn/art/2024/art_1.html'
    title='绍兴市人民政府办公室关于低空试验的实施意见'
    raw=('<li><a href="/art/2024/art_1.html">'+title+'</a>2024-04-08</li>').encode()
    rows=_municipal_list(raw,'https://jtj.sx.gov.cn/list.html')
    _board_check(len(rows)==1 and rows[0]['状态']=='候选' and rows[0]['详情链接']==page,'市级列表自检失败')
    article=('<h1>'+title+'</h1><p>发布机构：绍兴市人民政府办公室</p><p>文号：绍政办发〔2024〕901号</p>'
             '<p>发布日期：2024-04-08</p><p>有效性：现行有效</p><a href="/main901.pdf">原文</a>')
    row=_municipal_detail(article.encode(),page)
    _board_check(row['公布']=='2024-04-08' and row['原文链接'].endswith('/main901.pdf'),'市级主件自检失败')
    try:_municipal_detail(article.replace('文号：','引用文号：').encode(),page)
    except ValueError:pass
    else:raise ValueError('引用文号未拦截')
    return dict(离线通过=True,虚构演练=True,允许上传=False,总表已更改=False)
