"""Browser snapshots, pagination conflict, evidence and handling of untrusted links."""
import copy
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import quote

PC_ROOT=Path(__file__).resolve().parents[1]/'src'/'low-altitude-policy'/'scripts'
pc=runpy.run_path(str(PC_ROOT/'pagecheck.py'))
pc_home='https://demo.example.gov.cn/col/demo/index.html'


class PageCheckTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.data=pc['pc_demo'](self.root)

    def scan(self,body,source=pc_home):
        return pc['pc_scan'](body.encode(),source)

    def review(self,data=None):
        r=pc['pc_review'](self.root,self.data if data is None else data)
        self.assertFalse(r['允许自动结案'])
        self.assertFalse(r['末页确认'])
        return r

    def replace_page(self,n,old,new):
        row=self.data['页面'][n-1]
        p=self.root/row['路径']
        body=p.read_text(encoding='utf-8')
        self.assertIn(old,body)
        p.write_bytes(body.replace(old,new).encode())
        row['摘要值']=hashlib.sha256(p.read_bytes()).hexdigest()

    def test_complete_still_needs_manual_review(self):
        r=self.review()
        self.assertEqual(r['边界候选'],'页数边界')
        self.assertEqual(r['附件数'],1)
        self.assertEqual(r['附件字节一致数'],0)
        self.assertEqual(r['页面'][0]['首条']['日期'],'2026-01-02')

    def test_dynamic_redirect_hidden_and_article(self):
        cases=[('<script src="jpage.js"></script>','动态壳'),('<script>location.replace("/art/abc")</script>','跳转待核'),
               ('<meta http-equiv="refresh" content="0;url=next">','跳转待核'),('<h1>403 Forbidden</h1>','受阻'),
               ('<article>示例正文</article>','单篇'),('<a href="/art/1.html">一</a>','列表')]
        for html,kind in cases:
            self.assertEqual(self.scan(html)['类型'],kind)
        r=self.scan('<body style="visibility:hidden"><a href="a.zip">下载</a><a href="./a.zip">附件</a><div hidden><a href="b.zip">附件</a></div></body>')
        self.assertEqual(len(r['附件候选']),1)
        self.assertTrue(r['正文初始隐藏'])

    def test_unicode_attachment_and_query(self):
        name='【附件1】示例（2024—2027年）.pdf'
        r=self.scan(f'<a href="dir/{name}">附件</a><a href="dir/{quote(name)}">重复</a>'
                    '<a href="/downfile.jsp?classid=0&amp;filename=test.pdf">下载</a>')
        self.assertEqual(len(r['附件候选']),2)
        self.assertIn(pc_home.replace('index.html','dir/'+quote(name)),r['附件候选'])
        self.assertIn('https://demo.example.gov.cn/downfile.jsp?classid=0&filename=test.pdf',r['附件候选'])

    def test_privacy_and_url_restrictions(self):
        bad=['/a.pdf?token=secret','/a.pdf?id=secret','/a.pdf?%54oken=abc','/a.pdf?ID=1&id=2',
             '/a.pdf?url=abc','/%2e%2e/a.pdf','/d%2ff.pdf','/%2574oken/a.pdf','https://demo.gov.cn.attacker.invalid/a.pdf',
             '//x:y@demo.gov.cn/a.pdf','javascript:download()','http://example.gov.cn/x.pdf','/a.pdf?id=1%0a2']
        r=self.scan(''.join(f'<a href="{u}">附件</a>' for u in bad))
        self.assertEqual(r['附件候选'],[])
        self.assertEqual(r['需现场核附件'],len(bad))
        self.assertNotIn('secret',json.dumps(r))

    def test_shtml_and_navigation(self):
        r=self.scan('<ul><li><a href="/other/common_list.shtml">通知公告</a></li>'
                    '<li><span>2026-01-03</span><a href="/drc/202601/c00_001.shtml">政策一</a></li></ul>')
        self.assertEqual(r['记录数'],1)
        self.assertEqual(r['末条']['日期'],'2026-01-03')

    def test_fake_last_page_and_disabled_next(self):
        self.replace_page(2,'</body>','<button>下一页</button></body>')
        self.assertEqual(self.review()['边界候选'],'未证明')
        self.replace_page(2,'<button>','<button disabled>')
        self.assertEqual(self.review()['边界候选'],'页数边界')

    def test_dates_and_temporal_boundary(self):
        self.data['开始']='2026-01-02'
        self.data['页面'].pop()
        self.assertEqual(self.review()['边界候选'],'未证明')
        self.replace_page(1,'2026-01-02','2026-01-01')
        self.assertEqual(self.review()['边界候选'],'时间边界')
        self.replace_page(1,'2026-01-01','日期待查')
        self.assertEqual(self.review()['边界候选'],'未证明')

    def test_repeat_and_wrong_count(self):
        self.replace_page(2,'article2.html','article1.html')
        self.assertEqual(self.review()['边界候选'],'未证明')
        self.replace_page(2,'article1.html','article2.html')
        self.replace_page(2,'共2页','共3页')
        self.assertEqual(self.review()['边界候选'],'未证明')

    def test_bad_manifest(self):
        for k,v in [('路径','../private'),('路径','missing.html'),('页码',True),('页码',4),('网址',pc_home+'?id=123'),
                    ('网址','https://example.gov.cn/evil/'),('摘要值','0'*64),('读取时间','2026-01-03T09:01:00+08:00'),
                    ('读取时间','2026-01-03T09:02:00'),('读取时间','2025-01-03T09:02:00+08:00')]:
            data=copy.deepcopy(self.data)
            data['页面'][1][k]=v
            self.assertEqual(self.review(data)['边界候选'],'未证明',k)

    def test_recheck_bytes_and_content(self):
        row={'链接':'https://sample.example.gov.cn/file.pdf','路径':'readback.pdf'}
        p=self.root/row['路径']
        self.data.update(附件=[row],应取附件数=2)
        good=b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF'
        p.write_bytes(good)
        row.update(摘要值=hashlib.sha256(good).hexdigest(),大小=len(good))
        r=self.review()
        self.assertEqual(r['附件字节一致数'],1)
        self.assertFalse(r['附件'][0]['内容完整已核'])
        self.assertIn('清单不符',[t['类别'] for t in r['补查队列']])
        p.write_bytes(good+b' ')
        self.assertEqual(self.review()['附件字节一致数'],0)
        p.write_bytes(b'<html>403</html>')
        row.update(摘要值=hashlib.sha256(p.read_bytes()).hexdigest(),大小=p.stat().st_size)
        self.assertEqual(self.review()['附件字节一致数'],0)

    def test_cli_roundtrip_and_no_overwrite(self):
        def run(*args):
            return subprocess.run([sys.executable,'-IB',str(PC_ROOT/'pagecheck.py'),*map(str,args)],
                                  capture_output=True,encoding='utf-8',timeout=15)
        folder=self.root/'demo'
        self.assertEqual(run('demo','--out',folder).returncode,0)
        r=run('review',folder/'清单.json','--out',self.root/'report')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(json.loads(r.stdout)['边界候选'],'页数边界')
        self.assertNotEqual(run('demo','--out',folder).returncode,0)
        r=run('scan',folder/'p1.html','--url',pc_home+'?token=confidential','--out',self.root/'no')
        self.assertNotEqual(r.returncode,0)
        self.assertNotIn('confidential',r.stderr)
        self.assertFalse((self.root/'no').exists())
