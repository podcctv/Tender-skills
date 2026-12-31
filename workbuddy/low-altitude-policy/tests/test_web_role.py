"""A staged HTML body becomes an attachment of a newly acquired PDF. All records are synthetic."""
import hashlib
import json
import unittest
from pathlib import Path

import test_team_cli as cli
import test_collab as fixtures

b=fixtures.b


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ChangedRole(unittest.TestCase):
    def setUp(self):
        self.c=c=fixtures.Collaboration()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.logs=c.folder/'logs'
        self.logs.mkdir()

    def scenario(self,pin=False,strip=False):
        c=self.c
        f=c.fixture
        self.send=['--run',c.call()['运行号'],'--key',c.key]
        c.call('upload',*self.send)
        self.ticket=next(c.home.rglob('ticket-*.json'))
        old=c.obj
        loc=old['相对目录'] if pin else old['旧相对目录']
        self.stage=c.folder/'续查'/'待上传'/loc/old['文件名']
        self.stage.parent.mkdir(parents=True,exist_ok=True)
        if not pin:
            blob=cli.load(self.ticket)
            blob.pop('原领取记录')
            blob.pop('上传原路径')
            cli.save(self.ticket,blob)
            (c.folder/old['暂存路径']).rename(self.stage)
        self.before=self.ticket.read_bytes()
        data=cli.load(f.results)
        v=data['文件版本'][0]
        self.marker='附件1：项目示例'
        self.annex={**data['附件'][0], '名称':'项目示例','附件标识':self.marker,'路径':old['路径'],
                    '摘要值':old['摘要值'],'大小':old['大小'],'链接':old['原文链接']}
        data['附件']=[self.annex]
        pdf=b'%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF'
        (c.folder/'evidence/main.pdf').write_bytes(pdf)
        self.pdfurl='https://example.gov.cn/current.pdf'
        v.update(原件路径='evidence/main.pdf',原文链接=self.pdfurl,大小=len(pdf),摘要值=sha(pdf))
        self.pdfsha=sha(pdf)
        cli.save(f.results,data)
        self.results=f.results.read_bytes()
        original='/'.join((c.data['目标'],loc,old['文件名']))
        payload=b'web export content'
        (self.logs/'web.bin').write_bytes(payload)
        self.web=dict(文件标识='node-x',远端路径=original.rsplit('.',1)[0] if strip else original,
                      节点类型='网页',已核=True,大小=len(payload),摘要值=sha(payload),回读路径='logs/web.bin')
        c.data.update(远端文件=[self.web])
        self.proof=dict(**self.web,原大小=old['大小'],原摘要=c.key,原路径=original,任务号='one',表标识='T-1',
                        原运行号=self.send[1],上传者已核=True,原传输已结束=True,自动转换已核=True,正文转附件已核=True,
                        原上传回执='logs/receipt.json',读取时间=c.now.isoformat())
        self.receipt=dict(nodeId='node-x',status='uploaded',requestId='unique-request',size=old['大小'],
                          path=str(self.stage).replace('/','\\'))
        self.verify()
        self.isolate=[*self.send,'--conversion','logs/verify.json','--no-inflight']
        return c

    def verify(self,**changes):
        receipt=self.logs/'receipt.json'
        cli.save(receipt,{**self.receipt,**changes})
        cli.save(self.logs/'verify.json',{**self.proof,'原上传回执摘要':sha(receipt.read_bytes())})

    def test_v15_resume_pdf_zip_index_and_replay(self):
        c=self.scenario()
        f=c.fixture
        view=c.call()
        self.assertEqual(view['网页转换核对'][0]['建议代码'],'WEB_CONVERSION_CHECK')
        self.assertEqual(view['网页转换核对'][0]['候选数'],1)
        self.assertEqual(view['上传恢复'][0]['远端路径'],self.web['远端路径'])
        self.assertIn('/附件_',view['上传恢复'][0]['新归档路径'])
        c.call('reopen',*self.send,'--no-inflight',error=True)
        self.assertFalse(c.call('isolate',*self.isolate)['已登记原件'])
        self.assertEqual(c.call()['网页转换核对'][0]['建议代码'],'WEB_PACKAGE_PENDING')
        f.team('--html-zip')
        both=cli.load(f.manifest)['待核上传']
        self.assertEqual(len(both),2)
        for item in both:
            if item['附件号']:
                c.candidate.update(原文链接=c.obj['原文链接'],附件标识=self.marker)
            else:
                c.candidate.update(原文链接=self.pdfurl)
            run=c.call()['运行号']
            args=['--run',run,'--key',item['上传键']]
            res=c.call('upload',*args)
            self.assertTrue(res['允许上传'])
            self.assertIn('/国家/',res['远端路径'])
            body=(c.folder/res['暂存路径']).read_bytes()
            remote=dict(文件标识='obj'+item['附件号'],已核=True,摘要值=sha(body),大小=len(body),远端路径=res['远端路径'])
            if item['附件号']:
                self.assertIn('/附件_项目示例_',remote['远端路径'])
                (self.logs/'fresh.zip').write_bytes(body)
                remote['回读路径']='logs/fresh.zip'
            c.data['远端文件'].append(remote)
            rec=c.call('settle',*args)
            doc={**rec['回执'],**rec['索引草稿']}
            b._check_archive_doc(doc)
            c.data['索引'].append(doc)
        self.assertEqual(doc['网页派生']['角色映射']['正文摘要'],self.pdfsha)
        self.assertEqual(doc['网页派生']['角色映射']['原摘要'],c.key)
        self.assertNotIn('unique-request',str(doc))
        self.assertNotIn(str(c.folder),str(doc))
        next(c.home.rglob('web-*.json')).unlink()
        after=c.call()
        self.assertEqual((after['未入索引'],after['上传恢复'],after['团队当前索引数']),([],[],2))
        self.assertEqual(f.results.read_bytes(),self.results)
        self.assertEqual(self.ticket.read_bytes(),self.before)
        moves=b._move_options(c.data['索引'])
        self.assertEqual(set(moves),{'node-x'})
        moved={**doc['网页派生'],'远端路径':moves['node-x']['新路径']}
        b._check_archive_doc({**doc,'网页派生':moved})
        for patch in (dict(附件标识='附件2：项目示例'),dict(标题='另一标题'),dict(发文地区='示例省'),
                      dict(网页派生={**moved,'远端路径':moved['远端路径'].replace('正文_', '附件_')}),
                      dict(网页派生={**moved,'角色映射':{**moved['角色映射'],'原摘要':'f'*64}})):
            with self.assertRaises(ValueError):b._check_archive_doc({**doc,**patch})

    def test_pin_extensionless_and_repeated_isolation(self):
        c=self.scenario(pin=True,strip=True)
        self.assertEqual(c.call()['网页转换核对'][0]['建议代码'],'WEB_CONVERSION_CHECK')
        first=c.call('isolate',*self.isolate)
        self.assertEqual(c.call('isolate',*self.isolate),first)
        self.assertEqual(c.call()['未入索引'],[])
        self.assertEqual(self.ticket.read_bytes(),self.before)

    def test_no_guessing(self):
        c=self.scenario()
        self.verify(nodeId='other')
        c.call('isolate',*self.isolate,error=True)
        self.verify(path=str(c.folder/'evidence/main.html'))
        c.call('isolate',*self.isolate,error=True)
        self.proof['正文转附件已核']=False
        self.verify()
        c.call('isolate',*self.isolate,error=True)
        self.proof['正文转附件已核']=True
        self.verify()
        self.stage.write_bytes(b'wrong')
        self.assertEqual(c.call()['网页转换核对'][0]['建议代码'],'WEB_PATH_CONFLICT')
        c.call('isolate',*self.isolate,error=True)
        self.assertEqual(self.ticket.read_bytes(),self.before)
        self.assertFalse(list(c.home.rglob('web-*.json')))

    def test_attachment_and_body_collision(self):
        c=self.scenario()
        old=c.call()['上传恢复'][0]
        for other in [old['旧归档路径'],old['新归档路径'],old['原正文候选'][0],old['旧归档路径'].rsplit('.',1)[0]]:
            c.data['远端文件']=[self.web,{**self.web,'文件标识':'another','远端路径':other}]
            self.assertEqual(c.call()['网页转换核对'][0]['建议代码'],'WEB_PATH_CONFLICT')
            c.call('isolate',*self.isolate,error=True)
        self.assertFalse(list(c.home.rglob('web-*.json')))

    def test_no_attachment_identity(self):
        c=self.scenario()
        data=cli.load(c.fixture.results)
        data['附件'][0].pop('附件标识')
        cli.save(c.fixture.results,data)
        self.assertIn('附件标识',str(c.call()['网页转换核对'][0]['缺项']))
        c.call('isolate',*self.isolate,error=True)

    def test_explicit_other_path_never_falls_back(self):
        c=self.scenario(pin=True)
        cli.save(self.ticket,{**cli.load(self.ticket),'上传原路径':'other'})
        self.assertEqual(c.call()['上传恢复'][0]['状态'],'凭证待核')
        c.call('isolate',*self.isolate,error=True)
