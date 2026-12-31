"""Synthetic scene row checks. No real people, credentials or team data."""
import argparse
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from test_automation import batch as b


class Scenes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = b._scenes_demo(self.root / 'fixture')
        self.doc = b.read(self.path)

    def review(self):
        copy = self.path.with_name('edited.json')
        copy.write_text(json.dumps(self.doc), encoding='utf-8')
        return b._scenes_review(copy)

    def run_cli(self, *args):
        parser = argparse.ArgumentParser()
        b._scenes_parser(parser.add_subparsers())
        return b._scenes_run(parser.parse_args(['scenes', *map(str, args)]))

    def test_demo_matches_rescan_and_refuses_existing_output(self):
        self.assertTrue(self.run_cli('selftest')['虚构示例'])
        out = self.root / 'output'
        info = self.run_cli('demo', '--out', out)
        self.assertEqual((info['需求'], info['能力'], info['待核']), (1, 1, 1))
        self.assertFalse(info['允许对外'])
        self.assertTrue(b.read(out / '演练' / '私有' / '场景清单.json')['虚构示例'])
        self.run_cli('review', self.path, '--out', self.root / 'replay')
        for name in ('场景复核.json', '需求.csv', '能力.csv', '待核.csv'):
            self.assertEqual((out / name).read_bytes(), (self.root / 'replay' / name).read_bytes())
        with self.assertRaises(FileExistsError):
            self.run_cli('demo', '--out', out)

    def test_no_free_text_in_report(self):
        src = self.root / '企业联系人示例.txt'
        src.write_text('能力清单 可提供无人机机巢\f拟采购无人机巡检 备注 示例甲 000-00000000 person@example.invalid'
                       '\f城市机会 低空起降场\f\f', encoding='utf-8')
        out = self.root / 'draft'
        info = self.run_cli('extract', src, '--supply', '1', '--demand', '2', '--opportunity', '3', '--out', out)
        self.assertEqual(info['空白或待识别页'], [4])
        path = out / '场景清单.json'
        doc = b.read(path)
        self.assertEqual([x['建议分类'] for x in doc['条目']], ['能力', '需求', '待判'])
        self.assertFalse(b._scenes_review(path)['需求'])
        doc.update(清单号='safe', 日期='2026-12-17', 来源已核=True)
        for n, row in enumerate(doc['条目']):
            row.update(原文已核=True, 实施地已核=True, 需求方已核=True, 条目号='X' + str(n),
                       行政代码='330604', 实施地区='浙江省/绍兴市/上虞区', 核验日='2026-12-18',
                       分类='需求', 标题='示例甲', 方向=['联系人'])
        b.write(out / 'checked.json', doc)
        result = self.root / 'result'
        final = self.run_cli('review', out / 'checked.json', '--out', result)
        self.assertEqual((final['需求'], final['能力'], final['待核']), (1, 0, 2))
        for file in result.iterdir():
            self.assertNotRegex(file.read_text(encoding='utf-8-sig'),
                                r'000-00000000|@|示例甲|联系人|能力清单 可提供|拟采购')
        self.assertFalse(b.read(result / '场景复核.json')['虚构示例'])

    def test_evidence_integrity_and_demo_isolation(self):
        for k, value in (('虚构示例', False), ('文件名', '../example.txt'), ('原件摘要', 'a' * 64)):
            self.doc = b.read(self.path)
            self.doc[k] = value
            with self.assertRaises(ValueError):
                self.review()
        for k, value in (('定位摘要', 'a' * 64), ('行号', 999), ('页码', True), ('条目号', 'R2')):
            self.doc = b.read(self.path)
            self.doc['条目'][0][k] = value
            with self.assertRaises(ValueError):
                self.review()
        self.doc = b.read(self.path)
        self.doc['条目'].append(self.doc['条目'][1])
        with self.assertRaises(ValueError):
            self.review()

    def test_mismatched_site_and_unchecked_demand_do_not_pass(self):
        for k, value in (('行政代码', '330600'), ('实施地区', '上虞区'), ('需求方已核', 1),
                         ('核验日', '2026-10-01'), ('实施地已核', False), ('原文已核', '是')):
            self.doc = b.read(self.path)
            self.doc['条目'][1][k] = value
            self.assertEqual(self.review()['需求'], [])
        self.doc = b.read(self.path)
        self.doc['来源已核'] = False
        self.assertEqual(self.review()['能力'], [])

    def test_stable_id_changes_only_with_identity(self):
        first = self.review()['需求'][0]
        self.doc['条目'][1]['核验日'] = '2026-12-29'
        second = self.review()['需求'][0]
        self.assertEqual(first['线索号'], second['线索号'])
        self.assertNotEqual(first['核验指纹'], second['核验指纹'])
        self.doc['条目'][1]['条目号'] = 'R4'
        self.assertNotEqual(first['线索号'], self.review()['需求'][0]['线索号'])

    def test_multi_line_and_ranges(self):
        src = self.root / 'sample.txt'
        src.write_text('页眉\n需求方拟建设低空\n\n无人机机巢\n\f低空巡检', encoding='utf-8')
        out = self.root / 'draft'
        self.run_cli('extract', src, '--opportunity', '1-2', '--join', '1:2-4', '--out', out)
        report = b._scenes_review(out / '场景清单.json')
        self.assertEqual(len(report['待核']), 3)
        row = next(x for x in report['待核'] if x['建议分类'] == '需求')
        self.assertEqual((row['定位'], row['方向']), ('第1页第2行至4行', ['机巢']))
        for options in (('--supply', '1', '--demand', '1-2'), ('--demand', '3'), ('--join', '1:2-3'),
                        ('--join', '1:2-4', '--join', '1:1-2')):
            with self.assertRaises(ValueError):
                self.run_cli('extract', src, *options, '--out', self.root / 'invalid')

    def test_reject_html_and_missing_local_tool(self):
        src = self.root / 'invalid.pdf'
        src.write_bytes(b'<html>forbidden</html>')
        with self.assertRaisesRegex(ValueError, 'PDF'):
            b._scenes_text(src)
        src.write_bytes(b'%PDF-1.4\n')
        with patch.object(subprocess, 'run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ValueError, 'pdftotext'):
                b._scenes_text(src)

    @unittest.skipUnless(shutil.which('pdftotext'), '本地未安装 pdftotext')
    def test_pdf_page_boundaries_with_local_tool(self):
        pdf = bytearray(b'%PDF-1.4\n')
        objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Count 2 /Kids [3 0 R 4 0 R] >>']
        for ref in (5, 6):
            objects.append(b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] '
                           b'/Resources << /Font << /F1 7 0 R >> >> /Contents %d 0 R >>' % ref)
        for mark in ('buyer', 'provider'):
            stream = f'BT /F1 14 Tf 20 200 Td ({mark}) Tj ET\n'.encode()
            objects.append(b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'endstream')
        objects.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
        offsets = []
        for n, obj in enumerate(objects, 1):
            offsets.append(len(pdf))
            pdf.extend(b'%d 0 obj\n' % n + obj + b'\nendobj\n')
        xref = len(pdf)
        pdf.extend(b'xref\n0 8\n0000000000 65535 f \n')
        for offset in offsets:
            pdf.extend(b'%010d 00000 n \n' % offset)
        pdf.extend(b'trailer\n<< /Root 1 0 R /Size 8 >>\nstartxref\n%d\n%%%%EOF\n' % xref)
        src = self.root / 'two-pages.pdf'
        src.write_bytes(pdf)
        _, pages = b._scenes_text(src)
        self.assertEqual([p[0] for p in pages], ['buyer', 'provider'])
