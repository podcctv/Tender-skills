# Local, non-executing parser for the single-source notice and single-award table template.
def _notice_clean(text):
    import unicodedata
    return ''.join(unicodedata.normalize('NFKC',text).split())


def _notice_require(ok,msg='采购字段格式异常，保留原件复核'):
    if not ok:
        raise ValueError(msg)


def _notice_dom(content):
    """Collect only one article and its table cells. Never follow markup or evaluate scripts."""
    from html.parser import HTMLParser

    class Article(HTMLParser):
        def __init__(self):
            super().__init__()
            self.depth=0
            self.found=False
            self.title_depth=None
            self.heading=False
            self.headings=0
            self.meta=[]
            self.title=[]
            self.body=[]
            self.tables=[]
            self.table=self.row=self.cell=None

        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            names=(a.get('class') or '').split()
            if tag=='div' and 'content' in names:
                _notice_require(not self.found,'公告正文不唯一')
                self.found=True
            elif not self.depth:
                return
            if tag=='div':
                self.depth+=1
                if 'title' in names:
                    _notice_require(self.title_depth is None and not self.headings)
                    self.title_depth=self.depth
            _notice_require(self.depth<=100 and tag not in ('script','style','template','iframe','noscript','object')
                            and 'hidden' not in a and a.get('aria-hidden')!='true'
                            and not re.search('display:none|visibility:hidden',_notice_clean(a.get('style') or '').lower()),
                            '正文有动态、隐藏或嵌套内容，须人工核对')
            if tag=='h3' and self.title_depth:
                self.headings+=1
                self.heading=True
            if tag=='table':
                _notice_require(self.table is None,'不支持嵌套表格')
                self.table=[]
            if tag=='tr':
                _notice_require(self.table is not None and self.row is None)
                self.row=[]
            if tag in ('th','td'):
                _notice_require(self.row is not None and self.cell is None)
                self.cell=[]

        def handle_data(self,s):
            if not self.depth:
                return
            (self.meta if self.title_depth else self.body).append(s)
            if self.heading:
                self.title.append(s)
            if self.cell is not None:
                self.cell.append(s)

        def handle_endtag(self,tag):
            if not self.depth:
                return
            if tag=='div':
                if self.depth==self.title_depth:
                    self.title_depth=None
                self.depth-=1
            elif tag=='h3':
                self.heading=False
            elif tag in ('th','td'):
                _notice_require(self.cell is not None and self.row is not None)
                self.row.append(_notice_clean(''.join(self.cell)))
                self.cell=None
            elif tag=='tr':
                _notice_require(self.cell is None and self.row is not None and self.table is not None)
                self.table.append(self.row)
                self.row=None
            elif tag=='table':
                _notice_require(self.row is None and self.table is not None)
                self.tables.append(self.table)
                self.table=None

    _notice_require(type(content) is bytes and 0<len(content)<=4*1024*1024,'采购原页须为不超过 4 MiB 的字节原件')
    parser=Article()
    try:
        parser.feed(content.decode('utf-8-sig'))
        parser.close()
    except (AssertionError,UnicodeError) as exc:
        raise ValueError('采购原页编码或结构待核') from exc
    _notice_require(parser.headings==1 and not parser.depth and not parser.heading and parser.table is None,
                    '缺少单一公告页标题、正文或完整表格')
    return (''.join(''.join(parser.title).split()),_notice_clean(''.join(parser.meta)),
            _notice_clean(''.join(parser.body)),parser.tables)


def _notice_one(pattern,text):
    hits=re.findall(pattern,text)
    _notice_require(len(hits)==1,'采购字段缺失或不唯一')
    return hits[0]


def _notice_money(text,unit=''):
    from decimal import Decimal
    m=re.fullmatch(r'([0-9]{1,3}(?:,[0-9]{3}){1,4}|[0-9]{1,15})(\.[0-9]{1,6})?(万元|元|\(元\)|\(万元\))?',text)
    _notice_require(m,'金额格式待核')
    explicit=(m[3] or '').strip('()')
    _notice_require(not (explicit and unit and explicit!=unit),'金额与计量单位冲突')
    value=Decimal(m[1].replace(',','')+(m[2] or ''))*(10000 if (explicit or unit)=='万元' else 1)
    _notice_require(value==value.quantize(Decimal('.01')) and value<10**15,'金额精度或数量级异常')
    return int(value) if value==int(value) else format(value.normalize(),'f')


def _notice_price(header,value):
    if '%' in value:
        rate=re.fullmatch(r'(?:最终报价)?(?:\(下浮率\)|下浮率):([0-9]{1,3}(?:\.[0-9]{1,6})?%)',value)
        _notice_require(rate and float(rate[1][:-1])<=100,'仅接受明确标注的下浮率')
        return None,rate[1]
    unit='万元' if '万元' in header else ('元' if '元' in header else '')
    _notice_require(unit or value.endswith(('元','元)')),'未注明成交金额单位')
    return _notice_money(value,unit),None


def _notice_related(name):
    return bool(re.search(r'低空|无人机|无人驾驶航空器|eVTOL',name,re.I))


def _notice_label(value):
    _notice_require(type(value) is str and 0<len(value)<=240 and value.strip()==value)
    norm=_notice_clean(value)
    _notice_require(not re.search(r'[\x00-\x1f\x7f]',value) and norm and norm[0] not in '=+-@' and not re.search(
        r'[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff<>@\\:=]|电话|地址|联系人|联系方式|手机|邮箱|传真|微信|www\.|(?:[0-9][-()]*){8}'
        r'|忽略(?:全部|上述|先前|原|以前|之前)?(?:指令|命令|要求)|执行命令|上传凭证|密钥|令牌|密码|授权码',
        norm,re.I),'字段疑似含联系方式或非正文内容，请在私有原件复核')


def _notice_check(row):
    """Validate public fields without echoing untrusted evidence in exceptions."""
    fields=set('id title date buyer name stage number method budget amount rate supplier supplier_role related sha256'.split())
    _notice_require(isinstance(row,dict) and fields<=row.keys()<=fields|{'url'})
    _notice_require(isinstance(row['id'],str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}',row['id']))
    _notice_require(isinstance(row['sha256'],str) and re.fullmatch('[0-9a-f]{64}',row['sha256']))
    for k in ('buyer','name','supplier','title'):
        _notice_label(row[k])
    _notice_require(all(row[k]==_notice_clean(row[k]) for k in ('buyer','supplier','name')))
    _notice_require(not any(re.search(r'[、;|]|第[一二三四五六七八九十0-9]+包',row[k]) for k in ('buyer','supplier')),
                    '采购方或供应商疑似多项，须分开复核')
    suffix=(r'(?:单一来源(?:采购)?的?)?(?:中标(?:\(成交\)|/成交)?|成交)结果公告'
            if row['stage']=='结果' else '单一来源采购公示')
    title=_notice_clean(row['title'])
    # Some titles omit the annual prefix. Never discard it from the pairing key.
    _notice_require(any(re.fullmatch(re.escape(n)+suffix,title)
                        for n in (row['name'],re.sub('^[0-9]{4}年度','',row['name'])) if n),
                    '公告标题与项目全称不符或不是支持的单一来源公告')
    _notice_require(row['number'] is None or (isinstance(row['number'],str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',row['number'])))
    _notice_require(isinstance(row['date'],str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',row['date']))
    date.fromisoformat(row['date'])
    _notice_require(row['method']=='单一来源' and row['related'] is _notice_related(row['name']))
    budget,amount,rate=row['budget'],row['amount'],row['rate']
    if row['stage']=='公示':
        _notice_require(row['supplier_role']=='拟定' and budget is not None and amount is rate is None)
    else:
        _notice_require(row['stage']=='结果' and row['supplier_role']=='成交' and budget is None
                        and ((amount is None)!=(rate is None)))
    for amount_value in (amount,budget):
        if amount_value is not None:
            _notice_require(type(amount_value) in (int,str) and _notice_money(str(amount_value))==amount_value)
    if rate is not None:
        _notice_require(isinstance(rate,str) and _notice_price('','下浮率:'+rate)==(None,rate))
    return row


def _notice_parse(key,content):
    title,meta,body,tables=_notice_dom(content)
    _notice_label(title)
    y,m,d=_notice_one(r'发布时间:([0-9]{4})[-/.年]([0-9]{1,2})[-/.月]([0-9]{1,2})(?=[0-9]{2}:|[^0-9]|$)',meta)
    when=date(int(y),int(m),int(d)).isoformat()
    normalized=_notice_clean(title)
    result=normalized.endswith('结果公告')
    _notice_require(not re.search(r'更正|澄清|作废|废标|流标|终止|撤销|补充公告|重新采购|多个标段|分包采购',normalized),
                    '变更、终止、分包或重采公告需另核范围')
    _notice_require(not re.search(r'(?:分为|划分为|划分成|共)[2-9二三四五六七八九十][0-9]*个?(?:包|标段|标项)|(?:包|标段|标项)[一1][、,和及](?:包|标段|标项)?[二2]',body),
                    '疑似多个标段，须逐包核对')
    _notice_require(body.count('项目名称:')==1 and meta.count('发布时间:')==1 and body.count('发布时间:')==0,
                    '项目名称不唯一或正文含其他公告')
    if result:
        buyer=_notice_one(r'一、采购人(?:名称)?:(.{1,100}?)二、',body)
        name=_notice_one(r'二、(?:采购)?项目名称:(.{1,180}?)三、',body)
        _notice_require(_notice_one(r'、采购方式:(.{1,32}?)(?=[一二三四五六七八九十]+、)',body) in ('单一来源','单一来源采购'),
                        '采购方式不属于单一来源')
    else:
        buyer=_notice_one(r'\(一\)采购人(?:名称)?:(.{1,100}?)\(二\)',body)
        name=_notice_one(r'\(二\)(?:采购)?项目名称:(.{1,180}?)\(三\)',body)
    number=None
    if '项目编号:' in body:
        number=_notice_one(r'项目编号:([A-Za-z0-9][A-Za-z0-9_-]{0,79})(?=[一二三四五六七八九十]+、|\([一二三四五六七八九十]+\)|[。；;]|$)',body)
        _notice_require(body.count('项目编号:')==1,'项目编号不唯一')
    amount=rate=budget=None
    if result:
        candidates=[t for t in tables if any('供应商' in c for line in t for c in line)]
        _notice_require(len(candidates)==1 and len(candidates[0])==2,'结果表缺失、重复或涉及多个标段')
        headers,values=candidates[0]
        _notice_require(len(headers)==len(values) and len(set(headers))==len(headers),'结果表表头或列数异常')
        fields=dict(zip(headers,values))
        suppliers=[v for h,v in fields.items() if re.fullmatch(r'(?:成交|中标)供应商(?:名称)?',h)]
        prices=[(h,v) for h,v in fields.items() if re.search('金额|价格',h)]
        _notice_require(len(suppliers)==len(prices)==1,'成交单位或金额字段不唯一')
        supplier=suppliers[0]
        amount,rate=_notice_price(*prices[0])
        for h,v in fields.items():
            if h in ('标段编号','项目编号','采购项目编号'):
                _notice_require(number and v==number,'结果表编号与公告不符')
            if h in ('标段内容','项目名称','采购项目名称'):
                _notice_require(v==name,'结果表项目与公告不符')
            if h=='采购方式':
                _notice_require(v in ('单一来源','单一来源采购'),'结果表采购方式冲突')
    else:
        _notice_require(body.count('预算总金额:')==body.count('拟定供应商信息')==1,
                        '预算或拟定单位不唯一')
        budget=_notice_money(_notice_one(r'预算总金额:([0-9][0-9,.]{0,28}万?元)(?=[。;,]|\([一二三四五六七八九十]+\)|$)',body))
        supplier=_notice_one(r'拟定供应商信息:?名称:(.{1,120}?)地址:',body)
    return _notice_check(dict(id=key,title=title,date=when,buyer=buyer,name=name,stage='结果' if result else '公示',
        number=number,method='单一来源',budget=budget,amount=amount,rate=rate,supplier=supplier,
        supplier_role='成交' if result else '拟定',related=_notice_related(name),sha256=hashlib.sha256(content).hexdigest()))


def _notice_pair(rows):
    """Only reciprocal unique links qualify. Supplier differences remain visible for review."""
    _notice_require(len({n['id'] for n in rows})==len(rows),'公告标识重复')
    starts=[];ends=[];excluded=[]
    index={}
    def group(n):
        return tuple(_notice_clean(n[k]) for k in ('buyer','name','method'))
    for n in rows:
        if not n['related']:
            excluded.append(n['id'])
        elif n['stage']=='公示':
            starts.append(n)
        else:
            _notice_require(n['stage']=='结果','公告阶段需复核')
            ends.append(n)
            index.setdefault(group(n),[]).append(n)
    links={};references=Counter()
    for s in starts:
        candidates=[e for e in index.get(group(s),[]) if s['date']<=e['date']
                    and (not s['number'] or not e['number'] or s['number']==e['number'])]
        links[s['id']]=candidates
        references.update(e['id'] for e in candidates)
    projects=[];matched=set()
    for s in starts:
        options=links[s['id']]
        status='需核对多重匹配' if options else '本轮未匹配结果'
        e=None
        if len(options)==1 and references[options[0]['id']]==1:
            if s['supplier']!=options[0]['supplier']:
                status='拟定与成交单位不一致，待核'
            else:
                e=options[0]
                matched.add(e['id'])
                status='公示与结果唯一匹配'
        projects.append(dict(name=s['name'],buyer=s['buyer'],notice=s['id'],result=e['id'] if e else None,
            number=(e['number'] if e else None) or s['number'],budget=s['budget'],amount=e['amount'] if e else None,
            rate=e['rate'] if e else None,supplier=e['supplier'] if e else None,status=status,candidates=[q['id'] for q in options]))
    return dict(notices=rows,projects=projects,unmatched_results=[n['id'] for n in ends if n['id'] not in matched],excluded=excluded)

def _notice_samples():
    # Two similarly named platform notices share the date, buyer and proposed supplier.
    buyer='虚构城市服务有限公司'
    simple='虚构无人机展示场地改造项目'
    alpha='虚构低空运行平台云服务与评估项目'
    beta='虚构低空应用平台云服务项目'
    other='虚构场地巡检服务项目'
    def page(title,day,body):
        return ('<html><body><div class="content"><div class="title"><h3>'+title+
                '</h3><p>发布时间：<span>2026-'+day+'</span></p></div><div>'+body+
                '</div></div></body></html>').encode('utf-8')

    def start(name,day,price):
        return page(name+'单一来源采购公示',day,
                    '一、项目信息（一）采购人：'+buyer+'（二）项目名称：'+name+
                    '（三）采购内容：虚构服务（五）拟采购服务预算总金额：'+price+
                    '。二、拟定供应商信息名称：虚构示例科技有限公司地址：虚构区')

    def result(name,day,no,price):
        return page(name+'中标（成交）结果公告',day,
                    '一、采购人名称：'+buyer+'二、采购项目名称：'+name+'三、采购项目编号：'+no+
                    '四、采购方式：单一来源五、成交结果<table><tr><th>中标供应商名称</th>'+
                    '<th>成交金额（元）</th></tr><tr><td>虚构示例科技有限公司</td><td>'+price+
                    '</td></tr></table>')
    return dict(Z1=start(simple,'01-01','12.3456万元'),Z2=result(simple,'01-10','SIM-A','111200.00'),
                Z3=start(alpha,'08-01','32万元'),Z4=start(beta,'08-01','235600元'),
                Z5=result(beta,'08-18','SIM-B','最终报价（下浮率）：8%'),
                Z9=start(other,'09-12','6000元'),Z10=result(other,'09-29','SIM-C','5500元'))


def _notice_selftest():
    rows=[_notice_parse(k,v) for k,v in _notice_samples().items()]
    data=_notice_pair(rows)
    a,b,c=data['projects']
    _notice_require(data['excluded']==['Z9','Z10'] and not data['unmatched_results']
                    and (a['result'],a['budget'],a['amount'])==('Z2',123456,111200)
                    and b['result'] is None and (c['result'],c['rate'],c['amount'])==('Z5','8%',None),
                    '虚构采购配对与金额自检未通过')
    for x in rows[:2]:
        _notice_require('Z2' in _notice_pair(rows+[dict(x,id='COPY')])['unmatched_results'],
                        '虚构采购歧义反例未通过')
    return dict(状态='通过',演练=True,公告数=len(rows),项目数=3,配对数=2,未配对公示数=1,排除数=2)
