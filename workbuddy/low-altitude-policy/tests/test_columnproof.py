"""Synthetic captured DOMs. No public requests or account data."""
import json
import unittest
from test_automation import batch as b


class ColumnProof(unittest.TestCase):
    page='https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/index.html'
    stem='/col/col1229265925/dkjjzcwj/'
    first='art/2026/art_00000000000000000000000000000001.html'

    def audit(self,body):
        return b._column_audit(self.page,('<html><body>'+body+'</body></html>').encode())

    def test_extra_generic_records_are_not_in_this_column(self):
        html=''.join(f'<li><a href="art/2026/art_{n:032x}.html">栏目模拟第{n}项</a></li>'
                     for n in range(1,18))
        html+='<a href="/col/else/art/2026/art_99.html">模拟其他栏目</a>'
        html+='<a href="/article/2019/a.html">模拟旧地址</a>'
        html+='<a href="/col/col100/index.html">首页</a>'
        self.assertEqual(b._feedback_scanner()(html.encode(),self.page)['记录数'],19)
        check=self.audit(html)
        self.assertEqual((check['本栏文章数'],check['本栏链接数'],check['跨栏目数'],check['导航数']),(17,17,2,1))
        self.assertEqual((check['标题冲突数'],check['重复数'],check['待核数']),(0,0,0))
        self.assertEqual(len(check['明细']),17)
        self.assertEqual(check['明细'][0]['路径'],self.stem+self.first)
        self.assertFalse(check['末页确认'] or check['允许上传'] or check['总表已更改'])
        self.assertTrue(check['仅为线索'])

    def test_empty_shell_and_hidden_links(self):
        anchor=f'<a href="{self.first}">测试页面</a>'
        html=''.join(f'<{t}>{anchor}</{t}>' for t in ['script','noscript','template','footer','nav'])
        check=self.audit(html+f'<div hidden>{anchor}</div>')
        self.assertEqual(check['状态'],'未核到本栏文章')
        self.assertEqual((check['本栏文章数'],check['本栏链接数'],check['明细']),(0,0,[]))
        self.assertFalse(check['末页确认'])

    def test_path_identity_title_conflict_and_duplicates(self):
        html=(f'<a href="{self.first}">文 件一</a>'
              f'<a href="{self.stem+self.first}"><span>文件一</span></a>')
        check=self.audit(html)
        self.assertEqual((check['本栏文章数'],check['重复数'],check['标题冲突数']),(1,1,0))
        check=self.audit(html+f'<a href="https://jtj.sx.gov.cn{self.stem+self.first}">文件二</a>')
        self.assertEqual((check['本栏文章数'],check['重复数'],check['标题冲突数']),(0,1,1))
        self.assertEqual(check['明细'][0]['状态'],'标题冲突')

    def test_untrusted_links_and_labels_are_not_echoed(self):
        bad=[self.first+'?s=PRIVATE',self.first+'#PRIVATE',self.first.replace('00001','bad'),
             'a/../'+self.first,'javascript:PRIVATE','https://jtj.sx.gov.cn.example.org'+self.stem+self.first]
        html=''.join(f'<a href="{link}">PRIVATE</a>' for link in bad)
        html+=f'<a href="{self.first}" onclick="PRIVATE">PRIVATE</a>'
        html+=f'<a href="{self.first}"></a>'
        html+=f'<a href="{self.first}">私人演练PRIVATE</a>'
        check=self.audit(html)
        self.assertEqual((check['本栏文章数'],check['跨栏目数'],check['待核数']),(1,1,7))
        self.assertNotIn('PRIVATE',json.dumps(check,ensure_ascii=False))

    def test_scope_cannot_be_rebased(self):
        self.assertEqual(b._column_audit(self.page+'?q=x',b'bad'),{})
        self.assertEqual(b._column_audit(self.page.replace('jtj','www'),b'bad'),{})
        with self.assertRaises(ValueError):self.audit('<base href="/">')
        with self.assertRaises(ValueError):self.audit('请先登录')

    def test_visible_requires_exact_article_path_and_excludes_conflicts(self):
        link='https://jtj.sx.gov.cn'+self.stem+self.first
        html=f'<a href="{self.first}">模拟政策文件</a>'
        data=html.encode()
        self.assertNotIn('可见本栏数',b._column_audit(self.page,data))
        self.assertEqual(b._column_audit(self.page,data,[])['可见本栏数'],0)
        visible=[dict(链接=link+'?name=PRIVATE',标题='不同地址'),dict(链接=self.page,标题='栏目')]
        self.assertEqual(b._column_audit(self.page,data,visible)['可见本栏数'],0)
        visible+=[dict(链接=link,标题='模拟政策文件')]*2
        self.assertEqual(b._column_audit(self.page,data,visible)['可见本栏数'],1)
        conflict=(html+html.replace('模拟政策文件','其他标题')).encode()
        self.assertEqual(b._column_audit(self.page,conflict,visible)['可见本栏数'],0)
        with self.assertRaises(ValueError):b._column_audit(self.page,data,[{}])

    def test_diagnostic_size_is_bounded(self):
        check=self.audit(''.join(f'<a href="art/2026/art_{n:032x}.html">模拟栏目</a>' for n in range(88)))
        self.assertEqual((check['本栏文章数'],len(check['明细']),check['明细省略数']),(88,64,24))
