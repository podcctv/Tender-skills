"""Shaoxing transport detail and PDF identity, offline synthetic fixtures only."""
import unittest

from test_automation import batch as b


class IssuedIdentity(unittest.TestCase):
    agency = '绍兴市交通运输局'
    number = '绍市交发〔2024〕901号'
    title = '绍兴市低空经济模拟工作实施细则'
    page = 'https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/art/2026/art_' + 'a'*32 + '.html'
    plan = {'开始': '2024-01-01', '基准日': '2026-12-31'}
    state = '<p>有效性：现行有效</p>'
    source = '<p>来源：市交通运输局</p>'
    date = '<p>发布时间：2026-07-24 09:02</p>'
    heading = agency + '文件\n' + number + '\n' + title
    pages = [heading + '\n为促进低空经济发展制定下列措施。', '本细则自2024年5月1日起施行。']

    def raw(self, extra='', *, source=source, title=title, state=state, date=date):
        return ('<html><body><h1>' + title + '</h1>' + date + source + state + extra +
                '<a href="/file.pdf?fileUrl=FAKE_SECRET">正式原文.pdf</a></body></html>').encode()

    def proof(self, raw=None, pages=pages, title=title):
        return b._issuer_proof(raw or self.raw(), self.page, title, pages, self.plan)

    def test_source_only_keeps_blanks(self):
        raw = self.raw('<p>引用文号：绍市交发〔2023〕1号</p><p>附件</p>', state='')
        report = b._issuer_page(raw, self.page, self.title)
        self.assertEqual('绍兴市交通运输局', report['来源'])
        self.assertEqual('2026-07-24', report['公布'])
        self.assertTrue(all(report[k] == '' for k in ['制发机关', '本件文号', '状态', '施行']))
        self.assertFalse(report['允许上传'])
        self.assertNotIn('FAKE_SECRET', str(report))
        with self.assertRaisesRegex(ValueError, 'CITY_VALIDITY'):
            self.proof(raw)
        with self.assertRaisesRegex(ValueError, 'NEW_CONTAINER'):
            self.proof(self.raw('<p>附件</p>'))

    def test_optional_blanks_are_distinct_from_contradictions(self):
        raw = self.raw('<p>发文机关：</p><p>文号：</p><p>有效性：—</p>', state='')
        result = b._issuer_page(raw, self.page, self.title)
        self.assertEqual(['制发机关', '本件文号', '状态', '施行'], result['待核'])
        for field in ['本件文号：绍市交发〔2024〕2号', '文号：无文号', '效力状态：失效']:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.proof(self.raw('<p>'+field+'</p>'))

    def test_header_not_source_proves_authority(self):
        report = self.proof()
        self.assertEqual((self.agency, self.number), (report['制发机关'], report['本件文号']))
        self.assertEqual('2024-05-01', report['施行'])
        self.assertEqual('2026-07-24', report['公布'])
        self.assertEqual('浙江省/绍兴市', report['发文地区'])
        self.assertEqual('细则', report['文种'])
        self.assertEqual((self.page, self.page), (report['原文链接'], report['详情链接']))
        self.assertNotIn('FAKE_SECRET', str(report))
        self.assertNotIn('允许上传', report)
        self.assertEqual(12, len(report))
        self.assertEqual(report, self.proof(self.raw('<p>文号：绍市交发[2024]901号</p><p>发布机构：'+self.agency+'</p>')))

    def test_realistic_inline_rows_and_simple_div(self):
        raw = self.raw(state='', source='', date='').replace(b'h1', b'div')
        metadata = ('<div><span>发布时间：2026-07-24 09:02:34</span>'
                    '<span>信息来源：绍兴市交通运输局</span><span>浏览次数：7</span></div>'
                    '<table><tr><td>有效性</td><td>有效</td></tr></table>')
        raw = raw.replace(b'<a ', metadata.encode()+b'<a ')
        self.assertEqual('有效性有效', self.proof(raw)['效力依据'])

    def test_wrapped_heading_and_number_families(self):
        agency = '绍兴市人民政府办公室'
        number = '绍政办发〔2024〕901号'
        prefix = 'ZJDC01-2024-0934\n' + agency + '文件\n' + number + '\n'
        wrapped = agency+'关于印发《'+self.title+'》的通知'
        for article, pdf in [(self.title, wrapped), (wrapped, wrapped), ('《'+self.title+'》', self.title),
                             (self.title, '《'+self.title+'》')]:
            with self.subTest(article=article,pdf=pdf):
                pages = [prefix+pdf+'\n为推动低空发展制定下列措施。', self.pages[1]]
                result = self.proof(self.raw(title=article), pages, article)
                self.assertEqual(article, result['标题'])
                self.assertEqual(agency, result['制发机关'])
                self.assertEqual(number, result['本件文号'])
        self.assertEqual(('绍兴市人民政府', '绍政发〔2024〕901号'), b._issuer_official(
            ['绍兴市人民政府文件 绍政发〔2024〕901号 '+self.title], self.title))

    def test_sx_record_number_never_whitelists_phone_numbers(self):
        registry = 'ZJDC01-2024-0934'
        official = registry + '\n绍兴市人民政府办公室文件\n绍政办发〔2024〕901号'
        self.assertFalse(b._discovery_sensitive(official))
        for wrong in [registry, '01-2024-0934', '附注'+official, official.replace('2024〕','2025〕'),
                      official.replace('办公室',''), official.replace('办发','发'),
                      official.replace('ZJDC01','ZJDC02'), official+' 0575-77777777',
                      official+'联系人：示例', official+' 13800000000', official+'内部文件']:
            with self.subTest(wrong=wrong):
                self.assertTrue(b._discovery_sensitive(wrong))

    def test_hint_is_limited_and_unverified(self):
        hint = b._issuer_hint(self.pages, self.title)
        self.assertEqual((self.agency, self.number), (hint['机关线索'], hint['文号线索']))
        self.assertTrue(hint['仅供复核'])
        self.assertFalse(hint['允许上传'])
        for wrong in ['根据'+self.heading, self.agency+self.title+'依据'+self.number,
                      self.agency+'引用文号：'+self.number+self.title,
                      self.heading.replace(self.number, '绍政办发〔2024〕901号'),
                      self.heading.replace(self.agency, '上虞区交通运输局'), 'FAKE_SECRET']:
            with self.subTest(wrong=wrong):
                bad = b._issuer_hint([wrong], self.title)
                self.assertEqual('', bad['文号线索'])
                self.assertNotIn('FAKE_SECRET', str(bad))
                with self.assertRaises(ValueError):
                    b._issuer_official([wrong], self.title)

    def test_detail_must_be_a_municipal_article(self):
        for page in [self.page+'?id=3', self.page.replace('jtj.', 'www.'), self.page.replace('dkjjzcwj', 'other')]:
            with self.subTest(page=page), self.assertRaisesRegex(ValueError, 'CITY_HOST'):
                b._issuer_page(self.raw(), page, self.title)
        for wrong in ['上虞区低空模拟管理办法', '绍兴市关于转发低空细则的通知', self.title+'政策解读', self.title+'（征求意见稿）']:
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                b._issuer_page(self.raw(title=wrong), self.page, wrong)
        for raw in [self.raw(title=self.title+'第二期'), self.raw(source=''), self.raw(date=''),
                    self.raw(source='<p>来源：浙江省交通运输厅</p>'), self.raw('<h2>'+self.title+'第二期</h2>'),
                    self.raw('<p>发布日期：2026-07-25</p>'), self.raw('<p>有效性：已废止</p>'),
                    self.raw('<p>本文有修改</p>'), self.raw('<p>内部资料</p>'),
                    self.raw('<a href="/ref">有效性：现行有效</a>', state=''),
                    self.raw('<a href="/ref">有效性有效</a>', state='')]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                b._issuer_page(raw, self.page, self.title)

    def test_no_inference_from_page_or_citations(self):
        for raw in [self.raw('<p>发文机关：绍兴市人民政府</p>'), self.raw('<p>文号：绍市交发〔2024〕2号</p>'),
                    self.raw('<p>有效性：有效</p>'), self.raw(state='<p hidden>有效性：有效</p>'),
                    self.raw('<p>施行日期：2024年5月2日</p>'), self.raw(date='<p>发布日期：2027-01-05</p>')]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.proof(raw)
        for extra in ['第一条：推进公共安全。', '本细则自公布之日起实施。', '自2027年1月1日起执行。',
                      '自2024年5月1日起施行。有效期至2026年1月1日。', self.pages[1]+'联系人：示例',
                      self.pages[1]+'原件另附', self.pages[1]+'部分修改', self.pages[1]+'市政府公报',
                      self.pages[1]+'征求意见稿', self.pages[1]+'附件列表', self.pages[1]+'有效期三年', '']:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.proof(pages=[self.pages[0], extra])
        with self.assertRaisesRegex(ValueError, 'CITY_DATE'):
            self.proof(pages=[self.pages[0].replace('2024', '2027'), self.pages[1]])
        good = self.proof(pages=[self.pages[0], self.pages[1]+'有效期至2027年12月31日。'])
        self.assertEqual('2027-12-31', good['届满'])
