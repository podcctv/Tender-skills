"""Local policy entry and attachment controls using fictional records only."""
import unittest
from unittest.mock import patch
from test_automation import batch as b


class Municipal(unittest.TestCase):
    page='https://jtj.sx.gov.cn/art/2024/art_901.html'
    parent='https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/index.html'
    agency='绍兴市人民政府办公室'
    title=agency+'关于低空飞行安全保障第901项工作的实施意见'
    issue='绍政办发〔2024〕901号'
    label='<p>发文字号：'+issue+'</p>'
    meta=('<p>发布机构：'+agency+'</p>'+label+'<p>发布时间：2024-04-08 10:00:09</p>'
          '<p>有效性：现行有效</p>')
    link='<a href="/main901.pdf">文件原文</a>'
    detail='<h1>'+title+'</h1>'+meta+link
    gateway=('/api-gateway/portal/document/download?fileUrl=%2Fuploads%2F2026%2Fabc123.pdf'
             '&amp;fileName=policy.pdf')

    def get(self,body):
        return b._municipal_detail(body.encode(),self.page)

    def listing(self,*entries):
        return b._municipal_list(''.join(entries).encode(),self.parent)

    def row(self,title=None,day='2024-04-08',suffix='901'):
        return f'<li><a href="/art/2024/art_{suffix}.html">{title or self.title}</a><span>{day}</span></li>'

    def test_municipal_only(self):
        titles=[self.title,'上虞区关于低空经济的实施意见','浙江省低空经济意见','关于低空经济的征求意见稿',
                '绍兴市低空经济团体标准','低空测试项目招标公告','低空经济工作会议',
                '绍兴市低空经济扶持办法（试行）','杭州市低空经济实施意见','绍兴市关于大气治理的实施意见']
        rows=self.listing(*(self.row(t,suffix=str(i)) for i,t in enumerate(titles)))
        hits=[v for v in rows if v['状态']=='候选']
        self.assertEqual([v['标题'] for v in hits],[self.title,titles[7]])
        self.assertEqual(hits[0]['公布'],'2024-04-08')
        self.assertEqual(self.listing(self.row(titles[-1])),[])

    def test_rendered_and_mixed_attributes(self):
        shell='<html><head><title>低空文件</title></head><body><ul id="list"></ul><script>page()</script></body></html>'
        self.assertEqual(self.listing(shell),[])
        entries=[self.row(self.title.replace('901',str(i)),suffix=str(i)) for i in range(17)]
        dom=shell.replace('</ul>',''.join(entries)+'</ul>')
        rows=self.listing(dom)
        self.assertEqual(len(rows),17)
        self.assertTrue(all(v['状态']=='候选' and '末页确认' not in v for v in rows))

    def test_visible_link_and_identity(self):
        row=self.row()
        hidden=['<template>'+row+'</template>','<div style="display:none">'+row+'</div>',
                '<aside>'+row+'</aside>', '<div hidden>'+row+'</div>', '<div aria-hidden="true">'+row+'</div>',
                '<div class="d-none">'+row+'</div>', '<script>'+row+'</script>', '<noscript>'+row+'</noscript>']
        bad=['http://www.sx.gov.cn/','//www.sx.gov.cn/','https://private.example.gov.cn/', 'javascript:']
        mixed=[row.replace('"/art/', '"'+u+'art/') for u in bad]+[row.replace('href=', 'href="x" href='),
               row.replace('href=', 'onclick="run()" href='),row.replace('.html"', '.html?token=abc"'),
               self.row('=HYPERLINK(低空经济管理实施意见)'),self.row('低空经济管理实施意见联系人及手机号码')]
        self.assertEqual(self.listing(*hidden,*mixed,row,row),[dict(
            标题=self.title,详情链接=self.page,公布='2024-04-08',状态='候选',代码='CITY_CANDIDATE')])
        for clash in (self.row('绍兴市低空经济扶持办法'),self.row(day='2025-01-02')):
            self.assertEqual(self.listing(row,clash)[0]['代码'],'CITY_CONFLICT')

    def test_municipal_detail(self):
        for html in [self.detail,self.detail.replace('10:00:09','10:00').replace('发文字号：','文号：'),
            self.detail.replace('<h1>','<div class="article-title">').replace('</h1>','</div>'),
            self.detail.replace('发布时间：2024-04-08 10:00:09','发布日期：2024年4月8日')]:
            result=self.get(html)
            self.assertEqual((result['标题'],result['制发机关'],result['本件文号']),(self.title,self.agency,self.issue))
            self.assertEqual((result['公布'],result['施行'],result['届满']),('2024-04-08','',''))
            self.assertEqual(result['原文链接'],'https://jtj.sx.gov.cn/main901.pdf')
            self.assertEqual(result['文种'],'意见')
            self.assertNotIn('公开归档',result)

    def test_discovery_identity_handoff(self):
        for item in (self.detail, self.detail.replace('10:00:09','10:00'), self.detail.replace('/main901.pdf',self.gateway)):
            result=self.get(item)
            result.update(施行=result['公布'],原件路径='evidence/main901.pdf')
            head=self.agency+self.issue+self.title+'本意见自发布之日起施行。'
            b._discovery_identity(result,result['发文地区'],b._discovery_portal(item.encode(),result),[head],
                                  {'开始':'2024-01-01','基准日':'2024-12-31'})

    def test_municipal_issuer(self):
        notice=self.detail.replace(self.agency,'绍兴市交通运输局').replace('绍政办发','绍市交发')
        self.assertEqual(self.get(notice)['本件文号'],'绍市交发〔2024〕901号')
        for prefix in ('演政办发','浙政办发','虞政办发','杭政办发','绍市交发','绍柯政发'):
            with self.subTest(prefix=prefix),self.assertRaisesRegex(ValueError,'CITY_NUMBER'):
                self.get(self.detail.replace('绍政办发',prefix))

    def test_table_layout_dates(self):
        table=('<table><tr><th>发布机构</th><td>'+self.agency+'</td><th>文号</th><td>'+self.issue+'</td></tr>'
               '<tr><th>发布日期</th><td>2024.4.8</td><th>时效性</th><td>有效</td></tr></table>')
        for meta in [table,self.meta.replace('<p>','<span>').replace('</p>','</span>')]:
            row=self.get(self.detail.replace(self.meta,meta)+'<p>施行日期：2024/5/1</p><p>有效期至：2027年12月31日</p>')
            self.assertEqual((row['公布'],row['施行'],row['届满']),('2024-04-08','2024-05-01','2027-12-31'))

    def test_missing_or_conflicting_labels(self):
        for html in [self.detail.replace(self.label,''),self.detail.replace('发文字号','引用文号'),
                     self.detail.replace('发文字号','相关文号'),self.detail.replace('发文字号','依据'),
                     self.detail.replace(self.label,'<div hidden>'+self.label+'</div>'),
                     self.detail+'<p>文号：绍政办发〔2024〕903号</p>',
                     self.detail.replace('发布机构','来源'),self.detail.replace('发布时间','更新时间'),
                     self.detail.replace('发布时间','成文日期'), self.detail.replace('2024-04-08','2024-02-31'),
                     self.detail.replace('发布时间',''), self.detail.replace('现行有效','有效期届满'),
                     self.detail.replace('有效性','状态'),self.detail.replace(self.issue,''),
                     self.detail.replace('有效性：现行有效',''),self.detail+'<p>效力状态：已废止</p>',
                     self.detail.replace('绍兴市人民政府办公室','绍兴市诸暨市人民政府办公室'),
                     self.detail.replace('绍兴市人民政府办公室','浙江省人民政府办公室'),
                     self.detail.replace('绍兴市人民政府办公室','绍兴市滨海新区管委会'),
                     self.detail.replace('实施意见','征求意见稿'), self.detail+'<p>本文有修改</p>']:
            with self.subTest(html=html),self.assertRaisesRegex(ValueError,'^CITY_'):
                self.get(html)

    def test_pdf_gateway_references(self):
        gateway=self.detail.replace('/main901.pdf',self.gateway)
        self.assertEqual(self.get(gateway)['原文链接'],'https://jtj.sx.gov.cn'+self.gateway.replace('&amp;','&'))
        for bad in [gateway.replace('fileName=', 'token='),gateway+self.link,gateway.replace('policy.pdf','policy.zip'),
                    self.detail.replace('/main901.pdf','https://other.gov.cn/a.pdf'),
                    self.detail.replace(self.link,'<a hidden href="/main901.pdf">原文</a>'),
                    self.detail+self.link.replace('901','999'), self.detail+'<a href="/extra.docx">附表</a>',
                    self.detail.replace(self.link,''),self.detail.replace('.pdf','.pdf?token=xx'),
                    self.detail.replace('href=', 'onclick="a()" href=')]:
            with self.subTest(bad=bad),self.assertRaisesRegex(ValueError,'CITY_'):
                self.get(bad)

    def test_challenge_and_host(self):
        for body in ['<base href="https://other.gov.cn/">','<meta http-equiv="refresh" content="0;url=/">',
                     '<title>访问受限</title>','<input type=password>']:
            with self.assertRaisesRegex(ValueError,'^CITY_BLOCK'):self.get(body+self.detail)
            with self.assertRaisesRegex(ValueError,'^CITY_BLOCK'):self.listing(body+self.row())
        for url in ['https://other.gov.cn/a.html', self.page+'?secret=xx','https://jtj.sx.gov.cn.attacker.cn/a.html']:
            with self.assertRaisesRegex(ValueError,'^CITY_HOST'):b._municipal_detail(self.detail.encode(),url)

    def test_selftest(self):
        with patch('urllib.request.build_opener') as get:
            self.assertTrue(b._municipal_selftest()['离线通过'])
            get.assert_not_called()
