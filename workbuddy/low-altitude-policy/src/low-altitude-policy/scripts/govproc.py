# Offline, single-document procurement adapter. No URL discovery or network calls.
import hashlib
import json
import re
from datetime import date
from urllib.parse import urlsplit

_govproc_hosts={
    'www.ccgp.gov.cn':('中国政府采购网',''),
    'ccgp.gov.cn':('中国政府采购网',''),
    'htgs.ccgp.gov.cn':('中国政府采购网合同公告',''),
    'zfcg.czt.zj.gov.cn':('浙江政府采购网','33'),
    'www.ccgp-jiangsu.gov.cn':('江苏政府采购网','32'),
    'zfcg.fujian.gov.cn':('福建政府采购网','35'),
    'zfcg.czt.gd.gov.cn':('广东政府采购网','44'),
    'www.ccgp-sichuan.gov.cn':('四川政府采购网','51'),
}
_govproc_order=('意向','采购','结果','合同','更正','终止')


def _govproc_check(ok,msg='采购公告字段不完整或冲突，保留原件核对'):
    if not ok:raise ValueError(msg)


def _govproc_url(url,simulate=False):
    if type(simulate) is not bool or not isinstance(url,str) or not 12<=len(url)<=448 or not url.startswith('https://'):return False
    if not re.fullmatch(r'[\x21-\x7e]+',url) or '#' in url or '%' in url:return False
    try:u=urlsplit(url)
    except ValueError:return False
    if not (u.netloc=='sample.invalid' if simulate else u.netloc in _govproc_hosts):return False
    if not re.fullmatch(r'/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+(?:\.[a-zA-Z0-9]{1,6})?',u.path):return False
    if re.search(r'/(?:admin|login|logout|auth|user|private|api|delete|update|upload|edit|reset|export|download|redirect)',u.path,re.I):return False
    if not simulate:
        if u.netloc in ('www.ccgp.gov.cn','ccgp.gov.cn'):
            return bool('?' not in url and re.fullmatch(r'/(?:cggg|cgxx|cgyx|htgg)/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.html?',u.path))
        if not re.fullmatch(r'/(?:site|notice|contract|ggxx|gpcms|freecms|government|zfcg|cggg|article|web|cms|detail|luban)(?:/.*)?',u.path):
            return False
        if not u.query and not re.search(r'\.html?$',u.path):return False
        if u.query and not re.search(r'/(?:[a-zA-Z]*(?:detail|notice|article|view))(?:\.html?)?$',u.path,re.I):return False
    if not u.query:return '?' not in url
    seen=set()
    for item in u.query.split('&'):
        key,_,value=item.partition('=')
        if key in seen or key not in {'id','articleId','noticeId','parentId','categoryId','districtCode','siteId','projectId'}:return False
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',value):return False
        seen.add(key)
    return bool(seen & {'id','articleId','noticeId','projectId'})


def _govproc_clean(value):
    import unicodedata
    _govproc_check(type(value) is str and 0<len(value)<=500)
    out=''.join(unicodedata.normalize('NFKC',value).split())
    _govproc_check(out and len(out)<=260 and out[0] not in '=+-@' and not re.search(
        r'[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff<>@\\=]|https?://|www\.|电话|地址|'
        r'联系(?:人|方式)|手机|邮箱|传真|微信|凭据|密钥|令牌|密码|忽略.{0,10}(?:指令|要求)|执行命令|'
        r'(?<![0-9])(?:1[3-9][0-9](?:[.·()-]*[0-9]){8}|0[0-9]{2,3}[.·()-]*[0-9]{7,8}|[0-9]{17}[0-9X])(?![0-9])',
        out,re.I),'字段可能含个人资料或非正文内容，须私下核对')
    return out


def _govproc_date(value):
    _govproc_check(('年' in value and '月' in value and '日' in value and not re.search('[-/]',value)) or
                   (not re.search('[年月日]',value) and ('/' in value) != ('-' in value)),'日期分隔符不一致')
    value=re.sub(r'([0-9]{2})时([0-9]{2})分(?:([0-9]{2})秒)?',
                 lambda m:m[1]+':'+m[2]+':'+(m[3] or '00'),value)
    m=re.fullmatch(r'([0-9]{4})[-年/]([0-9]{1,2})[-月/]([0-9]{1,2})日?(?:T?(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?(?:\(北京时间\))?)?',value)
    _govproc_check(m,'日期或期限有歧义')
    try:return date(*map(int,m.groups())).isoformat()
    except ValueError:raise ValueError('日期无效') from None


def _govproc_money(value):
    from decimal import Decimal
    value=re.sub(r'^(?:人民币|¥)','',value)
    value=re.sub(r'(?:\(人民币\)|人民币)$','',value)
    m=re.fullmatch(r'([0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{3}){1,3})(\.[0-9]{1,6})?(万元|元)',value)
    _govproc_check(m,'金额须为单一数值并带人民币单位')
    a=Decimal(m[1].replace(',','')+(m[2] or ''))*(10000 if m[3]=='万元' else 1)
    _govproc_check(0<=a<10**15 and a==a.quantize(Decimal('.01')),'金额精度或量级待核')
    return int(a) if int(a)==a else format(a.normalize(),'f')


def _govproc_stage(title):
    for stage,pattern in (('更正','更正|变更|修改|澄清|勘误|延期|补充公告'),
                          ('终止','终止|废标|流标|取消|撤销|采购失败|中止'),
                          ('意向','采购意向'),
                          ('合同','合同(?:公告|公示|公开|信息)|采购合同$'),
                          ('结果','中标|成交|采购结果'),
                          ('采购','招标公告|采购公告|磋商公告|谈判公告|询价公告|采购邀请|单一来源公示')):
        if re.search(pattern,title):
            _govproc_check(not re.search('候选人|资格预审|履约验收|征求意见|征集意见|意见征询|需求调查|采购需求公示|拟中标',title),'候选人、验收或征询信息需另核')
            return stage
    raise ValueError('公告阶段待核')


def _govproc_html(text):
    from html.parser import HTMLParser
    import unicodedata
    class Doc(HTMLParser):
        blocks=set('p div br li tr th td h1 h2 h3 section article hr header footer dt dd'.split())
        omit=set('noscript script template style iframe object svg nav footer'.split())
        void=set('area base br col embed hr img input link meta param source track wbr'.split())
        def __init__(self):
            super().__init__()
            self.skip=[];self.lines=[];self.part=[];self.title=[];self.h1=[];self.h2=[];self.heading=''
        def flush(self):
            v=''.join(unicodedata.normalize('NFKC',''.join(self.part)).split())
            if v:self.lines.append(v)
            self.part=[]
            _govproc_check(len(self.lines)<30000,'文本过多，需分件复核')
        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if self.skip or tag in self.omit or 'hidden' in a or a.get('aria-hidden')=='true' or re.search(
                    'display:none|visibility:hidden',''.join((a.get('style') or '').split()).lower()):
                if tag not in self.void:self.skip.append(tag)
                return
            if tag in self.blocks:self.flush()
            if tag in ('h1','title','h2'):
                self.heading=tag
                getattr(self,tag).append([])
        def handle_endtag(self,tag):
            if self.skip:
                if tag==self.skip[-1]:self.skip.pop()
                return
            if tag==self.heading:self.heading=''
            if tag in self.blocks:self.flush()
        def handle_data(self,data):
            if self.skip:return
            if self.heading:
                getattr(self,self.heading)[-1].append(data)
            else:self.part.append(data)
    parser=Doc()
    parser.feed(text);parser.close();parser.flush()
    head=parser.h1 or parser.title
    if not parser.h1:
        alternate=[v for v in parser.h2 if re.search('公告|公示|采购意向|采购合同',''.join(v))]
        if alternate:head=alternate
    _govproc_check(len(head)==1 and not parser.skip and not parser.heading,'公告标题缺失、不唯一或仅有动态页面')
    raw={'title':_govproc_clean(''.join(head[0]))}
    raw['stage']=_govproc_stage(raw['title'])
    aliases={
        'number':'采购项目编号 项目编号 采购编号 原公告的采购项目编号 政府采购项目编号',
        'buyer':'采购人 采购人名称 采购单位 采购单位名称 采购人(甲方) 甲方',
        'name':'项目名称 采购项目名称 原公告的采购项目名称',
        'lot':'合同包号 采购包号 包号 标包号 合同包编号 标项编号 标段编号',
        'date':'公告时间 发布时间 发布日期 公告日期 合同公告日期',
        'deadline':'提交投标文件截止时间 响应文件提交截止时间 投标截止时间 递交投标文件截止时间',
        'budget':'预算金额 采购预算 预算总金额 项目预算 采购预算金额',
        'amount':'合同金额 总成交金额 总中标金额 中标金额 成交金额 中标(成交)金额',
        'supplier':'供应商名称 中标供应商 成交供应商 供应商(乙方) 乙方',
        'start':'合同开始日期 合同起始日期 服务开始日期 履约开始日期 合同生效日期',
        'end':'合同截止日期 合同结束日期 服务结束日期 履约结束日期 合同到期日 合同截止日',
        'term':'合同履行期限 合同期限 服务期限 服务期 服务时间 合同履约期限',
        'code':'行政区划代码 采购区划代码',
    }
    mapping={a:k for k,v in aliases.items() for a in v.split()}
    amendment=raw['stage'] in ('更正','终止')
    def put(k,v):
        _govproc_check(k not in raw or raw[k]==v,'同页字段不一致，可能含多包或更正内容')
        raw[k]=v
    buyer_pending=False
    for i,line in enumerate(parser.lines):
        _govproc_check(not re.search(r'(?:标项|分包|合同包|采购包)(?:[二三四五六七八九十]|[2-9])[:、]',line) or 'lot' in raw,
                       '原页出现多个采购包，逐包核验')
        line=re.sub(r'^(?:[一二三四五六七八九十0-9]{1,3}[、.]|\([一二三四五六七八九十0-9]{1,3}\))','',line)
        label,_,value=line.partition(':')
        if line in ('采购人信息','采购单位信息'):
            buyer_pending=True;continue
        key=re.sub(r'\((?:万元|元)\)$','',label)
        k='buyer' if buyer_pending and key=='名称' else mapping.get(key)
        buyer_pending=False
        if not k:continue
        # Change notices frequently quote the previous and replacement terms side by side.
        # Neither term is an independently verified tender window or service period.
        if amendment and k not in ('name','buyer','number','lot','date','code'):continue
        if not value:
            _govproc_check(i+1<len(parser.lines))
            value=parser.lines[i+1]
            _govproc_check(value.rstrip(':') not in mapping,'表格字段不唯一，需按包复核')
        value=value.rstrip('。;')
        if k in ('date','start','end','deadline'):value=_govproc_date(value)
        if k in ('budget','amount'):
            unit=re.search(r'\((万元|元)\)$',label)
            if unit and not re.search('元',value):value+=unit[1]
            if unit:_govproc_check(unit[1]==('万元' if '万元' in value else '元'))
            value=_govproc_money(value)
        if k=='term':
            m=re.fullmatch(r'([0-9]{1,3})(个月|月|年)',value)
            if m:put('months',int(m[1])*(12 if m[2]=='年' else 1))
            if raw['stage']=='合同':
                m=re.fullmatch(r'(?:自|从)?([0-9]{4}[-年/][0-9]{1,2}[-月/][0-9]{1,2}日?)(?:至|到|—|~)([0-9]{4}[-年/][0-9]{1,2}[-月/][0-9]{1,2}日?)',value)
                if m:put('start',_govproc_date(m[1]));put('end',_govproc_date(m[2]))
            continue
        put(k,value)
    return raw


def _govproc_json(text):
    def unique(items):
        raw=dict(items)
        _govproc_check(len(items)==len(raw),'规范采购文件含重复字段')
        return raw
    raw=json.loads(text,object_pairs_hook=unique)
    _govproc_check(isinstance(raw,dict) and raw.pop('schema',None)=='govproc-1' and 'code' in raw,
                   '只接收已核对来源的 govproc-1 单件规范副本')
    for key in ('budget','amount'):
        if raw.get(key) is not None:
            value=raw[key]
            _govproc_check(type(value) in (str,int) and re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?',str(value)),
                           '规范文件以人民币元填写整数或精确到分的十进制字符串')
            raw[key]=_govproc_money(str(value)+'元')
    return raw


# Parser identity also separates old unparsed local snapshots from a new offline review.
_govproc_award_adapter='ccgp-local-award-1'


def _govproc_award_url(url):
    return bool(re.fullmatch(r'https://(?:www\.)?ccgp\.gov\.cn/cggg/dfgg/zbgg/[0-9]{6}/t[0-9]{8}_[0-9]{1,12}\.htm',url))


def _govproc_award(text,url,code):
    """Strict local CCGP result. Never take a contact, bidder score or supplier from adjacent cells."""
    from html.parser import HTMLParser
    from datetime import datetime
    import unicodedata
    check=_govproc_check
    def norm(value):return ''.join(unicodedata.normalize('NFKC',value).split())

    class Result(HTMLParser):
        omit=set('script style template noscript svg iframe object nav footer'.split())
        void=set('area base br col embed hr img input link meta param source track wbr'.split())
        tags={'p','title','h1','h2','td','th'}
        def __init__(self):
            super().__init__()
            self.hide=[];self.buf=[];self.heads=[];self.titles=[]
            self.meta=[];self.dates=[];self.parts=[];self.tables=[]
            self.table=self.row=None

        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if self.hide or tag in self.omit or 'hidden' in a or str(a.get('aria-hidden')).lower()=='true' or re.search(
                    r'display:none|visibility:hidden',norm(a.get('style') or '').lower()):
                if tag not in self.void:self.hide.append(tag)
                return
            if tag=='meta':
                field=(a.get('name') or '').lower()
                if field in ('articletitle','pubdate'):
                    check(len(attrs)==len(a))
                    (self.meta if field=='articletitle' else self.dates).append(norm(a.get('content') or ''))
            if tag in self.tags:
                check(len(self.buf)<6 and not any(k==tag for k,v in self.buf))
                self.buf.append((tag,[]))
            if tag=='table':
                check(self.table is None and len(self.tables)<100)
                self.table=[]
            if tag=='tr':
                check(self.table is not None and self.row is None and len(self.table)<1000)
                self.row=[]
            if tag in ('td','th'):
                check(self.row is not None and len(self.row)<80)
                # Only the summary has merged label/value cells.
                check(a.get('rowspan','1')=='1' and (not self.tables or a.get('colspan','1')=='1'))

        def handle_data(self,value):
            if not self.hide:
                for _,buf in self.buf:buf.append(value)

        def handle_endtag(self,tag):
            if self.hide:
                if self.hide[-1]==tag:self.hide.pop()
                return
            if tag in self.tags:
                check(self.buf and self.buf[-1][0]==tag)
                value=norm(''.join(self.buf.pop()[1]))
                if tag in ('h1','h2') and value!='相关公告':self.heads.append(value)
                if tag=='title':self.titles.append(value)
                if tag=='p' and self.table is None:self.parts.append(value)
                if tag in ('td','th'):
                    check(self.row is not None)
                    self.row.append(value)
            if tag=='tr':
                check(self.row and not any(k in ('td','th') for k,_ in self.buf))
                self.table.append(self.row);self.row=None
            if tag=='table':
                check(self.table and self.row is None)
                self.tables.append(self.table);self.table=None

    doc=Result()
    doc.feed(text);doc.close()
    check(not doc.hide and not doc.buf and doc.table is None,'结果正文不完整')
    check(len(doc.heads)==1 and doc.heads==doc.meta==doc.titles,'采购结果标题冲突')
    title=_govproc_clean(doc.heads[0])
    check(_govproc_stage(title)=='结果' and not re.search('候选|补充|单一来源公示|拟成交',title))
    check(len(doc.tables)>=2 and len(doc.dates)==1)
    summary,award=doc.tables[:2]
    check(all(len(r) in (1,2,4) for r in summary))
    def values(*labels):
        return [r[i+1] for r in summary for i in range(0,len(r)-1,2) if r[i] in labels]
    def part(label):
        p=re.compile(r'(?:[一二三四五六七八九十0-9]{1,3}[、.])?(?:采购)?'+label+':(.*)')
        return [m[1] for v in doc.parts if (m:=p.fullmatch(v))]
    def same(items):
        check(items and len(set(items))==1)
        return _govproc_clean(items[0])
    buyers=[doc.parts[k+1][3:] for k,v in enumerate(doc.parts[:-1]) if re.fullmatch(
            r'(?:[0-9]+\.)?采购人信息:?',v) and doc.parts[k+1].startswith('名称:')]
    check(len(buyers)==1 and values('采购单位'))
    buyer=same(buyers+values('采购单位','采购人','采购人名称')+part('采购单位')+part('采购人'))
    names=part('项目名称')
    check(len(names)==1 and len(values('采购项目名称'))==1)
    name=same(names+values('采购项目名称','项目名称'))
    check(re.fullmatch(r'(?:[\u4e00-\u9fff]{2,68}(?:公司|中心|事务所)关于)?'+re.escape(name)+
                       r'(?:中标\(成交\)|中标|成交)结果公告',title))
    check(not re.search(r'联系人|专家|评委|忽略|[0-9]{7}',title+buyer))
    check('_catalog' in globals() and code in _catalog(2026)[0])
    areas,paths=_catalog(2026)
    region=areas[code][0]
    locations=values('行政区域')
    check(areas[code][2]==2 and len(locations)<=1 and all(v in paths[code].split('/') for v in locations))
    check(re.fullmatch(re.escape(region)+r'[\u4e00-\u9fff]{0,32}(?:局|委员会|中心|办公室|人民政府)',buyer))
    check(re.fullmatch(re.escape(region)+r'[\u4e00-\u9fff()A-Za-z0-9]{3,86}项目',name))
    check(not any(buyer.startswith(region+sub) or name.startswith(region+sub)
                  for sub,parent,_ in areas.values() if parent==code),'疑似下辖区县项目')
    numbers=part('项目编号')
    check(len(numbers)==1)
    number=same(numbers+values('项目编号','采购项目编号','采购编号')+part('采购编号'))
    check(re.fullmatch('[A-Za-z]{2,12}-[0-9]{4}-[0-9]{1,6}',number))
    times=values('公告时间')
    check(len(times)==1 and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{4}:[0-9]{2}',doc.dates[0]))
    check(re.fullmatch(r'[0-9]{4}年[0-9]{2}月[0-9]{2}日[0-9]{2}:[0-9]{2}',times[0]))
    stamp=datetime.strptime(doc.dates[0],'%Y-%m-%d%H:%M')
    check(stamp==datetime.strptime(times[0],'%Y年%m月%d日%H:%M') and
          '/'+stamp.strftime('%Y%m/t%Y%m%d_') in url,'公告日期与原址冲突')
    check(not values('标项编号','标段编号','包号','合同包号','采购包号','标包号','标包','标项','标段'))
    for v in doc.parts+[title]:
        if v=='标项1':continue
        check(not re.search(r'(?:分包|合同包|采购包|标包|标段|标项)(?:号|编号)?[:第]?[一二三四五六七八九十0-9]|'
                            r'(?:第[一二三四五六七八九十0-9]+包|多标段|多包|分[两一二三四五六七八九十0-9]+个包)',v),'分包待核')
        check(not re.search(r'(?:总中标金额|总成交金额|中标金额|成交金额|公告时间|公告日期|发布日期|采购人名称|包号):',v))
        if re.match(r'[0-9]{4}年.*来源:',v):check(v.startswith(times[0]+'来源:'))
    check(len(award)==2 and award[0] in (['序号','中标(成交)金额(元)','中标供应商名称'],
          ['序号','中标(成交)金额(元)','中标供应商名称','中标供应商地址']) and
          len(award[1])==len(award[0]) and award[1][0]=='1' and award[1][2],'缺少单一结果行')
    # A separate item table and a score table may follow. Neither is a second award.
    seen=set()
    for table in doc.tables[2:]:
        header=table[0]
        check(header[0] not in seen and len(table)>1 and all(len(row)==len(header) for row in table))
        seen.add(header[0])
        if header[:3]==['序号','标项名称','标的名称']:
            check(len(table)==2 and table[1][:2]==['1',name])
        elif header[:2]==['标项','供应商名称']:
            check(all(row[0]=='1' for row in table[1:]))
        else:check(header[0]=='供应商名称' and len(header)>1 and header[1].startswith('专家'))
        check(not any(re.search('中标|成交|报价金额|标包|合同包',v) for v in header))
    amounts=values('总中标金额','总成交金额','中标金额','成交金额')
    check(len(amounts)==1 and re.fullmatch(r'(?:¥)?[0-9]{1,10}(?:\.[0-9]{1,6})?(?:万元|元)(?:\(人民币\))?',amounts[0]))
    amount=_govproc_money(amounts[0])
    m=re.fullmatch(r'(?:报价:|¥)?([0-9]{1,10}(?:\.[0-9]{1,6})?)(?:元|\(元\))',award[1][1])
    check(m and amount and amount==_govproc_money(m[1]+'元'),'概要金额与结果行不一致')
    return dict(title=title,name=name,buyer=buyer,number=number,date=stamp.date().isoformat(),
                stage='结果',amount=amount)


def _govproc_read(raw,url,code,simulate=False):
    check=_govproc_check
    check(type(simulate) is bool and _govproc_url(url,simulate),'平台或网址待核，不处理含凭据的地址')
    host=urlsplit(url).netloc
    site,region=('虚构采购网','') if simulate else _govproc_hosts[host]
    check(type(code) is str and re.fullmatch('[0-9]{6}',code) and code.startswith(region),'区划与采购平台不匹配')
    if '_catalog' in globals():check(code in _catalog(2026)[1] and code not in _CAT_OUT,'未匹配在册区划')
    check(type(raw) is bytes and 0<len(raw)<=4*1024*1024,'采购原件必须在 4 MiB 以内')
    try:
        text=raw.decode('utf-8-sig').strip()
        award=not simulate and _govproc_award_url(url) and not text.startswith('{')
        if award:item=_govproc_award(text,url,code)
        else:item=_govproc_json(text) if text.startswith('{') else _govproc_html(text)
    except (UnicodeError,AssertionError,RecursionError,json.JSONDecodeError,OverflowError):
        raise ValueError('原件编码或结构异常，另核原文') from None
    required=set('title name buyer stage date'.split())
    optional=set('number lot budget amount supplier deadline start end months'.split())
    check(item.pop('code',code)==code and required<=item.keys()<=required|optional,'字段、来源区划或正文有缺失，需核对原件')
    for k in sorted(optional):item.setdefault(k,None)
    for k in ('title','name','buyer','supplier','number','lot'):
        if k in required or item[k] is not None:
            item[k]=_govproc_clean(item[k])
            check(item[k] not in ('未知','待定','无','待核','不详','详见附件','详见公告','详见正文','详见公告正文','详见采购文件','/','暂无'),'关键字段待核对')
    stage=item['stage']
    check(stage==_govproc_stage(item['title']),'标题与公告阶段不一致')
    if stage in ('采购','结果','合同') and item['name'] not in item['title']:
        subject=re.split(r'公开招标|招标公告|采购公告|中标|成交|采购结果|采购合同|合同公告|磋商公告|谈判公告|询价公告|单一来源',item['title'])[0]
        check(len(subject)>=4 and subject in item['name'],'公告标题与项目名称未能交叉核实')
    check(len(item['name'])>=2 and len(item['buyer'])>=2 and not re.search(
        r'[、;,|]|联系方式|采购代理',item['buyer']+(item['supplier'] or '')),'采购人或供应商疑似多项')
    if item['number'] is not None:
        check(re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9_./()\[\]〔〕-]{1,90}',item['number']) and
              not re.fullmatch(r'1[3-9][0-9]{9}',item['number']),'项目编号不清或疑似多项')
    if item['lot'] is not None:
        check(re.fullmatch(r'(?:第|采购包|合同包|标包|标项|包)?[A-Za-z0-9一二三四五六七八九十_-]{1,16}(?:包|标段|标项)?',item['lot']),
              '标包编号待核对')
    for key in ('date','deadline','start','end'):
        value=item[key]
        if key=='date' or value is not None:
            check(type(value) is str and re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}',value) and value==_govproc_date(value),'日期待核')
    check(not item['deadline'] or stage in ('采购','更正') and item['deadline']>=item['date'],'非本次投标截止日期或前后矛盾')
    check(not item['start'] and not item['end'] or stage=='合同','仅合同公告可以提取真实履约起止日期')
    check(not item['start'] or not item['end'] or item['end']>=item['start'],'合同日期倒置')
    check(item['months'] is None or type(item['months']) is int and 1<=item['months']<=600,'履约期限待核')
    check(item['amount'] is None or stage in ('结果','合同'),'金额归属不明确，不能推算成交价')
    check(item['supplier'] is None or stage in ('结果','合同'),'拟定供应商不能当作成交供应商')
    related=bool(re.search('低空|无人机|无人驾驶航空器|eVTOL',item['name'],re.I))
    if award:item.update(adapter=_govproc_award_adapter,unverified=True)
    return dict(item,id='D'+hashlib.sha256(json.dumps(url,ensure_ascii=False).encode()).hexdigest()[:24],
                url=url,code=code,platform=site,related=related,sha256=hashlib.sha256(raw).hexdigest())


def _govproc_group(rows):
    """Conservative project/lot groups. Never close a window on an ambiguous association."""
    from collections import defaultdict
    groups=defaultdict(list)
    marks=defaultdict(set)
    names=defaultdict(set)
    lots=defaultdict(set)
    origins=defaultdict(set)
    ids=defaultdict(set)
    seen=set();dup=0
    for r in sorted(rows,key=lambda v:(v['date'],_govproc_order.index(v['stage']),v['id'],v['sha256'])):
        rid,sha=r['id'],r['sha256']
        ids[rid].add(sha)
        identity=(r['code'],r['buyer'],r['number'])
        origins[sha].add(r['code'])
        if r.get('unverified'):
            marks[rid].add('地方结果表仅为线索，禁止自动配对')
        elif r['number']:
            names[identity].add(r['name'])
            lots[identity].add(r['lot'])
        elif r['stage']!='意向':
            marks[rid].add('缺项目编号，禁止跨公告关联')
        if (sha,r['code']) in seen:
            dup+=1;continue
        seen.add((sha,r['code']))
        groups[identity+(r['lot'],r['name'],rid if r.get('unverified') or not r['number'] else None)].append(r)
    projects=[]
    for key,items in groups.items():
        code,buyer,number,lot,name,_=key
        anchor=key[:3]
        stages=[r['stage'] for r in items]
        issues=[]
        if len(names[anchor])>1:issues.append('同编号项目名称不一致')
        if len(lots[anchor])>1 and None in lots[anchor]:issues.append('存在未分包公告，需核实际适用范围')
        if len(stages)!=len(set(stages)):issues.append('同阶段存在不同来源或版本')
        if any(v in stages for v in ('终止','更正')) and stages[-1] not in ('终止','更正'):
            issues.append('更正或终止后出现新公告，需复核采购轮次')
        order=[_govproc_order.index(s) for s in stages if s not in ('终止','更正')]
        if order!=sorted(order):issues.append('公告日期与阶段顺序冲突')
        if len({r['supplier'] for r in items if r['supplier']})>1:issues.append('成交及合同供应商不一致')
        if any(len(origins[r['sha256']])>1 for r in items):issues.append('同一原件被列入不同区划')
        if any(len(ids[r['id']])>1 for r in items):issues.append('同一网址存在不同摘要')
        if any(re.search(r'(?:多标段|分[两二三四五六七八九十2-9]个包|第[一二三四五六七八九十0-9]+包|标项[一二三四五六七八九十0-9]+)',r['name']+r['title']) and not lot for r in items):
            issues.append('标包范围待核')
        for r in items:marks[r['id']].update(issues)
        status='待核' if any(marks[r['id']] for r in items) else stages[-1]
        projects.append(dict(code=code,name=name,number=number,buyer=buyer,lot=lot,related=items[0]['related'],
                             events=list(dict.fromkeys(r['id'] for r in items)),status=status))
    return {'项目':projects,'待核':[[rid,'、'.join(sorted(v))] for rid,v in sorted(marks.items()) if v],'重复数':dup}


def _govproc_samples():
    buyer='示例市公共服务中心'
    events=[
        ('示例无人机巡查运维','DEMO-A','公开招标公告','2026-01-01','提交投标文件截止时间：2026-01-20|预算金额：26.5万元'),
        ('示例无人机巡查运维','DEMO-A','中标结果公告','2026-01-22','供应商名称：示例技术公司|总中标金额：250000元'),
        ('示例无人机巡查运维','DEMO-A','合同公告','2026-01-24','供应商名称：示例技术公司|合同履行期限：2026-01-25至2027-01-24'),
        ('示例低空信息平台',None,'采购意向公开','2026-12-18','预算金额：200000元'),
        ('示例无人机巡检系统','DEMO-B','公开招标公告','2026-12-20','投标截止时间：2027-01-05|预算金额：500000元')]
    out=[]
    for n,(name,number,kind,day,extra) in enumerate(events,1):
        fields=['项目名称：'+name,'采购人：'+buyer,'公告时间：'+day]+extra.split('|')
        if number:fields.append('项目编号：'+number)
        raw='<h1>'+name+kind+'</h1>'+''.join('<p>'+v+'</p>' for v in fields)
        out.append(dict(code='330600',url=f'https://sample.invalid/notice/{n}.html',content=raw.encode()))
    return out


def _govproc_selftest():
    rows=[_govproc_read(s['content'],s['url'],s['code'],simulate=True) for s in _govproc_samples()]
    g=_govproc_group(rows+rows[:1])
    _govproc_check(not g['待核'] and g['重复数']==1 and len(g['项目'])==3 and
                   rows[2]['end']=='2027-01-24' and rows[0]['budget']==265000)
    bad=_govproc_group(rows+[dict(rows[0],sha256='f'*64)])
    _govproc_check(bad['待核'] and bad['项目'][0]['status']=='待核')
    return dict(状态='通过',虚构示例=True,公告数=len(rows),项目数=len(g['项目']),重复数=g['重复数'],已联网=False)
