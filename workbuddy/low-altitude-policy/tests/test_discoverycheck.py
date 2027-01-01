"""Synthetic portal responses and a small two-page PDF. No live contacts or external calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import unittest

import test_cycle

b = test_cycle.b


def _discovery_pdf(pages):
    """Build a regular cross-reference table and page tree, without requiring a PDF package."""
    kids = ' '.join(f'{6 + i * 2} 0 R' for i in range(len(pages)))
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        f'<< /Type /Pages /Count {len(pages)} /Kids [{kids}] >>'.encode(),
        b'<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>',
        b'<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /FontDescriptor 5 0 R '
        b'/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> >>',
        b'<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 /Ascent 880 /Descent -120 '
        b'/CapHeight 700 /StemV 90 /ItalicAngle 0 /FontBBox [-25 -254 1000 880] >>']
    for page in pages:
        stream = b'BT /F1 12 Tf 50 770 Td 20 TL\n'
        for i in range(0, len(page), 35):
            stream += b'<' + page[i:i + 35].encode('utf-16be').hex().encode() + b'> Tj T*\n'
        stream += b'ET\n'
        objects.extend([b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] '
                        b'/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>' % (len(objects) + 2),
                        b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'endstream'])
    raw = b'%PDF-1.7\n'
    table = [b'0000000000 65535 f \n']
    for i, body in enumerate(objects, start=1):
        table.append(b'%010d 00000 n \n' % len(raw))
        raw += b'%d 0 obj\n' % i + body + b'\nendobj\n'
    return (raw + b'xref\n0 %d\n' % len(table) + b''.join(table)
            + b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(table), len(raw)))


def _discovery_example(folder, job, vid='V901'):
    """Return a visit suitable for cycle record, a private review and the expected version."""
    n = vid[1:]
    area = job['地区']
    agency = area.split('/')[-1] + '人民政府办公室'
    title = agency + '关于低空飞行安全保障第' + n + '项工作的实施意见'
    number = '演政办发〔2024〕' + n + '号'
    pages = [agency + number + title + '为促进低空经济高质量发展，现制定以下措施。第一条，健全安全管理制度。',
             '第二条，做好低空飞行保障，统筹管理无人机起降设施。本意见自2024年5月1日起施行。' + agency + '2024年4月1日']
    pdf = _discovery_pdf(pages)
    basis = '有效性：现行有效'
    source = (f'<html><head><title>{title}</title></head><body><h1>{title}</h1><p>发布机构：{agency}</p>'
              f'<p>文号：{number}</p><p>发布日期：2024-04-08</p><p>{basis}</p>'
              f'<a href="/main{n}.pdf">文件原文</a></body></html>').encode()
    flags = dict.fromkeys('逐页可读 独立主件 文号归属 无敏感信息 允许公开 效力已核'.split(), True)
    packet = dict(详情链接=f'https://example.gov.cn/notice{n}.html', 详情路径=f'evidence/notice{n}.html',
                  详情摘要=hashlib.sha256(source).hexdigest(), 详情状态=200,
                  原文链接=f'https://example.gov.cn/main{n}.pdf', 原件路径=f'evidence/main{n}.pdf',
                  摘要值=hashlib.sha256(pdf).hexdigest(), 大小=len(pdf), 原件状态=200,
                  发文地区=area, 发文层级='市级', 制发机关=agency, 标题=title, 本件文号=number, 文种='意见',
                  公布='2024-04-08', 施行='2024-05-01', 届满='', 状态='现行有效', 效力依据=basis,
                  页数=len(pages), 逐页文本=pages, 逐项核验=flags)
    (folder/'evidence').mkdir(exist_ok=True)
    (folder/packet['详情路径']).write_bytes(source)
    (folder/packet['原件路径']).write_bytes(pdf)
    attempt = dict(编号='检索日志:S0001', 方法='政府公开栏目', 结果='进展', 原因='核到正式发布页',
                   下一步='复核独立主件', 网址=packet['详情链接'], 证据=packet['详情路径'], HTTP状态=200)
    row = {k:v for k,v in packet.items() if k in b.FIELDS['文件版本'].split()}
    row.update(版本号=vid, 文件号='F'+n, 地区=area, 正文='完整', 应取附件数=0, 原件定位='第1至2页', 公开归档=True)
    return attempt, packet, row


class DiscoveryCheck(unittest.TestCase):
    def setUp(self):
        private = TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.folder = Path(private.name)
        self.job = dict(地区='示例省/演示市')
        self.visit, self.packet, self.row = _discovery_example(self.folder,self.job)
        self.visit.update(摘要值=self.packet['详情摘要'],采集号='a'*32)
        b.write(self.folder/'plan.json', dict(开始='2024-01-01', 基准日='2025-01-01',
                地区与检索组=[dict(任务号='S0001', **self.job)]))
        self.source = (self.folder/self.packet['详情路径']).read_bytes()
        self.raw = (self.folder/self.packet['原件路径']).read_bytes()

    def review(self, attempt=None, **updates):
        return b._discovery_check(self.folder,self.job,attempt or self.visit,{**self.packet,**updates},'V901')

    def altered_page(self, source):
        (self.folder/self.packet['详情路径']).write_bytes(source)
        self.packet['详情摘要'] = self.visit['摘要值'] = hashlib.sha256(source).hexdigest()

    def altered_pdf(self, pdf):
        (self.folder/self.packet['原件路径']).write_bytes(pdf)
        self.packet.update(大小=len(pdf), 摘要值=hashlib.sha256(pdf).hexdigest())

    def reject(self, code='NEW_', attempt=None, **updates):
        with self.assertRaisesRegex(ValueError, '^'+code) as err:
            self.review(attempt, **updates)
        for key in ('原件路径','详情路径','标题','本件文号','原文链接','详情链接','摘要值'):
            self.assertNotIn(self.packet[key], str(err.exception))

    def test_portal_or_original_same_receipt_no_private_data_export(self):
        self.assertEqual(self.review(),self.row)
        visit = dict(self.visit, 网址=self.packet['原文链接'], 证据=self.packet['原件路径'],
                     摘要值=self.packet['摘要值'], 记录号='a'*20)
        self.assertEqual(self.review(visit), self.row)
        self.assertFalse(set(self.row) - set(b.FIELDS['文件版本'].split()))
        self.assertFalse(set(self.row).intersection(('逐页文本','逐项核验','详情路径','详情摘要','采集号')))
        self.assertEqual((self.folder/self.packet['原件路径']).read_bytes(), self.raw)
        self.assertEqual((self.folder/self.packet['详情路径']).read_bytes(), self.source)
        self.assertEqual(len(list(self.folder.rglob('*'))),4)

    def test_no_permission_or_unreviewed_flags(self):
        for key in self.packet['逐项核验']:
            for bad in (False,1,None,'true'):
                self.reject('NEW_REVIEW',逐项核验={**self.packet['逐项核验'],key:bad})
        self.reject(公开归档=True)
        self.reject(页数='2')
        self.reject(页数=3)
        self.reject(逐页文本=['不可读']*2)
        self.reject(逐页文本=list(reversed(self.packet['逐页文本'])))

    def test_attempt_and_identity_must_match(self):
        for changes in [dict(编号='检索日志:S0002'), dict(证据=self.packet['原件路径']),
                        dict(摘要值=self.packet['摘要值']), dict(网址='https://example.gov.cn/else.html'),
                        dict(采集号=''),dict(结果='无新增'),dict(HTTP状态=304),dict(HTTP状态=200.0)]:
            self.reject(attempt=dict(self.visit,**changes))
        for changes in [dict(发文地区='示例省/异地市'),dict(发文层级='县级'),dict(制发机关='异地市人民政府办公室'),
                        dict(本件文号='无文号'),dict(本件文号='演政办发〔2024〕902号'),dict(标题='待核'),
                        dict(制发机关='演示市人民政府'),
                        dict(标题='=1+1'),dict(状态='有效'),dict(效力依据='未见废止'),dict(文种='公告'),
                        dict(公布='2023-04-08'),dict(施行='2024-04-01'),dict(届满='2024-12-31')]:
            self.reject(**changes)

    def test_non_public_mixed_or_unsafe_sources(self):
        for changes in [dict(详情状态=403),dict(原件状态=302),dict(原件状态=200.0),
                        dict(详情路径='../evidence/notice901.html'),dict(原件路径='evidence/.hidden.pdf'),
                        dict(原文链接='https://example.gov.cn.invalid/x.pdf'),
                        dict(原文链接='https://example.gov.cn/a.pdf?token=demo'),
                        dict(原文链接='http://example.gov.cn/a.pdf'),dict(详情链接='https://example.net/notice'),
                        dict(大小=len(self.raw)+1),dict(摘要值='0'*64),dict(详情摘要='0'*64)]:
            self.reject(**changes)

    def test_substitute_or_hidden_portal_link(self):
        for doc in [self.source.replace(b'<a ',b'<a hidden '),
                    self.source.replace(b'<a ',b'<!--<a ').replace(b'</a>',b'</a>-->'),
                    self.source.replace(b'<a ',b'<script><a ').replace(b'</a>',b'</a></script>'),
                    self.source.replace(b'901.pdf',b'902.pdf'),
                    self.source.replace(b'<head>',b'<head><base href="https://other.gov.cn/">'),
                    self.source.replace('文号'.encode(),'相关引用'.encode()),
                    self.source.replace('现行有效'.encode(),'现行有效（已修改）'.encode())]:
            self.altered_page(doc)
            self.reject()

    def test_container_rejection_even_with_updated_file_digest(self):
        for raw in [self.raw+b'garbage',b'%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF',
                    self.raw.replace(b'/Catalog',b'/Encrypt'),self.raw.replace(b'/Count 2',b'/Count 3'),
                    self.raw.replace(b'/Catalog',b'/JScript'),self.raw.replace(b'/Catalog',b'/Launch '),
                    self.raw.replace(b'BT ',b'XX '),self.raw.replace(b'6 0 R 8 0 R',b'6 0 R 6 0 R'),
                    _discovery_pdf(['完全不同的第一份文件。','完全不同的第二页。'])]:
            self.altered_pdf(raw)
            self.reject()

    def test_contact_and_collection_quarantine(self):
        for item in ['隐含私人联系邮箱 demo@example.invalid','受限资料，内部文件',
                     '联系\u200b人','1 3 8 0 0 0 0 0 0 0 0','咨询 0575-12345678','私人身份证号']:
            self.reject('NEW_PRIVACY',逐页文本=[self.packet['逐页文本'][0],self.packet['逐页文本'][1]+item])
        for item in ['征求意见稿','附件说明','政府公报','附表','汇编','招标公告']:
            self.reject('NEW_CONTAINER',逐页文本=[self.packet['逐页文本'][0]+item,self.packet['逐页文本'][1]])

    def test_nested_area_accepts_qualified_issuer_only_for_own_level(self):
        self.job['地区'] = '示例省/演示市/示范区'
        (self.folder/'plan.json').unlink()
        b.write(self.folder/'plan.json', dict(开始='2024-01-01', 基准日='2025-01-01',
                地区与检索组=[dict(任务号='S0001', **self.job)]))
        self.altered_page(self.source.decode().replace('演示市','演示市示范区').encode())
        self.packet.update(发文地区=self.job['地区'], 发文层级='县级')
        for field in ('标题','制发机关'):
            self.packet[field]=self.packet[field].replace('演示市','演示市示范区')
        self.packet['逐页文本']=[s.replace('演示市','演示市示范区') for s in self.packet['逐页文本']]
        self.altered_pdf(_discovery_pdf(self.packet['逐页文本']))
        self.assertEqual(self.review()['发文层级'],'县级')
        self.job['地区']='示例省/演示市'
        (self.folder/'plan.json').unlink()
        b.write(self.folder/'plan.json',dict(开始='2024-01-01', 基准日='2025-01-01',
                地区与检索组=[dict(任务号='S0001', **self.job)]))
        self.reject('NEW_REGION',发文地区=self.job['地区'],发文层级='市级')

    def test_disallow_shared_original(self):
        path=self.folder/self.packet['原件路径']
        try:(self.folder/'alias.pdf').hardlink_to(path)
        except OSError:self.skipTest('hard links unavailable')
        self.reject()
