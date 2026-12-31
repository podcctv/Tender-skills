"""Synthetic tests of the local team routing manifest. No remote calls."""
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
import zipfile


SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
SPEC = importlib.util.spec_from_file_location('batch', SOURCE)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class TeamTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        (self.base/'evidence').mkdir()
        self.url = 'https://example.gov.cn/art/notice.html'
        self.version = {'版本号':'V1','标题':'示例《正文》/修订：?*','制发机关':'示例机关',
                        '正文':'完整','公开归档':True,'发文层级':'县级','发文地区':'示例省/示例市/示例区',
                        '原文链接':self.url, **self.save('evidence/sample.html',b'<p>original</p>', True)}
        self.attachment = {'版本号':'V1','附件号':'A1','名称':'附表','状态':'已核','可读性':'可读',
                           '完整性':'完整','定位':'首行','链接':self.url,'公开归档':True,
                           **self.save('evidence/table.txt',b'fixture')}

    def save(self,path,body,main=False):
        (self.base/path).write_bytes(body)
        facts = batch.file_facts(self.base,path)
        if main:
            facts['原件路径'] = facts.pop('路径')
        return facts

    def candidates(self,versions,attachments=()):
        return batch.team_candidates(self.base, {'文件版本':versions,'附件':attachments})

    def test_routing_and_names(self):
        for level,area,folder in [('国家级','国家','国家'),
                                  ('省级','示例省','国家/示例省'),
                                  ('市级','示例省/示例市','国家/示例省/示例市'),
                                  ('县级','示例省/示例市/示例区','国家/示例省/示例市/示例区'),
                                  ('功能区','示例省/示例市/示例新区','国家/示例省/示例市/示例新区'),
                                  ('县级','北京市/北京市/示例区','国家/北京市/示例区'),
                                  ('市级','重庆市','国家/重庆市'),
                                  ('县级','示例省/示例市/演示县','国家/示例省/示例市/演示县'),
                                  ('县级','示例省/示例市/县级市','国家/示例省/示例市/县级市')]:
            with self.subTest(level=level,area=area):
                items,skip = self.candidates([{**self.version,'发文层级':level,'发文地区':area}],[self.attachment])
                self.assertEqual(skip,[])
                self.assertEqual([i['附件号'] for i in items],['','A1'])
                for i in items:
                    self.assertEqual(i['相对目录'],folder+'/示例正文修订')
                    self.assertIn(i['摘要值'][:24],i['文件名'])
                    self.assertNotRegex(i['文件名'],r'[<>:"/\\|?*]')
                    self.assertEqual(i['原文链接'],self.url)
                    self.assertEqual(i['大小'],(self.base/i['路径']).stat().st_size)

    def test_national_source_does_not_use_applicability(self):
        for extra in [{'发文地区':'','地区':'示例省/示例市/示例区'}, {'发文层级':'省级'},
                      {'发文地区':'示例省/../示例区'}, {'正文':'待补'}, {'公开归档':'true'},
                      {'公开归档':1},{'原文链接':'https://example.gov.cn.invalid/path'},
                      {'原文链接':self.url+'?access_token=fixture'}, {'摘要值':'0'*64}]:
            with self.subTest(modified=extra):
                items,skip = self.candidates([{**self.version,**extra}],[self.attachment])
                self.assertFalse(items)
                self.assertEqual(len(skip),2)
                self.assertTrue(all(i['原因'] for i in skip))

    def test_attachments_require_separate_approval_and_parent(self):
        for extra in [{'版本号':'missing'}, {'状态':'待核'}, {'公开归档':False},
                      {'链接':'https://example.invalid'}, {'可读性':'未读'}]:
            items,skip = self.candidates([self.version],[{**self.attachment,**extra}])
            self.assertEqual([i['版本号'] for i in items],['V1'])
            self.assertEqual(skip[0]['附件号'],'A1')
        self.assertFalse(self.candidates([self.version,self.version],[self.attachment])[0])

    def test_embedded_and_duplicate_bytes_are_not_resent(self):
        embedded = {**self.attachment,'角色':'内嵌表格',
                    **batch.file_facts(self.base,self.version['原件路径'])}
        items,skip = self.candidates([self.version, {**self.version,'版本号':'V2'}],[embedded])
        self.assertEqual([i['附件号'] for i in items],[''])
        self.assertEqual([i['摘要值'] for i in skip],[self.version['摘要值']]*2)

    def test_no_private_or_executable_files(self):
        for path,body in [('notes.txt',b'test'), ('evidence/.secret.txt',b'test'),
                          ('evidence/cookies.txt',b'test'),('evidence/检索日志.txt',b'test'),
                          ('evidence/x.cmd',b'data'),('evidence/x.exe.txt',b'test'),
                          ('evidence/fake.html',b'MZxxx'),('evidence/notes.txt',b'Authorization: example'),
                          ('evidence/fake.pdf',b'not a PDF')]:
            with self.subTest(path=path):
                item = {**self.version,**self.save(path,body,True)}
                self.assertFalse(self.candidates([item])[0])
        self.assertFalse(self.candidates([{**self.version,'原件路径':'evidence/../notes.txt'}])[0])

    def test_office_container_restrictions(self):
        for embedded in [False,True]:
            stream = io.BytesIO()
            with zipfile.ZipFile(stream,'w') as z:
                z.writestr('word/document.xml','<sample/>')
                if embedded:
                    z.writestr('word/vbaProject.bin',b'test')
            a = {**self.attachment,**self.save('evidence/table.docx',stream.getvalue())}
            items,skip = self.candidates([self.version],[a])
            self.assertEqual(len(items),1 if embedded else 2)
            self.assertEqual(bool(skip),embedded)


if __name__ == '__main__':
    unittest.main()
