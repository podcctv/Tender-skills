"""Read-only extraction. Optional real Poppler fixture, synthetic input only."""
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib

from test_automation import batch as b
from test_discoverycheck import _discovery_pdf


def _flate(pages):
    """Compress content streams and rebuild the synthetic file's classic xref."""
    doc=_discovery_pdf(pages)
    result=b'%PDF-1.7\n'
    table=[b'0000000000 65535 f \n']
    for obj in re.findall(rb'(?ms)^\d+ 0 obj\n.*?\nendobj\n',doc):
        if b'\nstream\n' in obj:
            stream=zlib.compress(obj.split(b'\nstream\n',1)[1].split(b'endstream',1)[0])
            obj=obj.split(b'<<',1)[0]+b'<< /Filter /FlateDecode /Length %d >>\nstream\n'%len(stream)+stream+b'\nendstream\nendobj\n'
        table.append(b'%010d 00000 n \n'%len(result))
        result+=obj
    return (result+b'xref\n0 %d\n'%len(table)+b''.join(table)+
            b'trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n'%(len(table),len(result)))


class LocalPDF(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.rel='evidence/sample.pdf'
        self.path=self.root/self.rel
        self.path.parent.mkdir()
        self.pages=['示例市人民政府办公室关于加强低空飞行管理的通知',
                    '第二条实施日期与保障制度以本文件为准']
        self.raw=_flate(self.pages)
        self.output=''.join(p+'\n\f' for p in self.pages).encode()
        self.sha=hashlib.sha256(self.raw).hexdigest()
        self.path.write_bytes(self.raw)
        self.g=b._pdfproof_extract.__globals__

    def call(self,processor,tool=None):
        with patch.dict(self.g,{'_pdfproof_tool':lambda folder,exe:(self.path,b._evidencecare_stat(self.path)),
                               '_pdfproof_run':processor}):
            return b._pdfproof_extract(self.root,self.rel,self.sha,tool)

    def test_pages_and_seal(self):
        def fake(exe,raw):
            self.assertEqual(raw,self.raw)
            return self.output,b'',0
        pages=self.call(fake)
        self.assertEqual(pages,self.pages)
        proof=b._pdfproof_seal(self.raw,pages)
        self.assertEqual(proof['页数'],2)
        self.assertTrue(b._pdfproof_check(self.raw,pages,proof))
        self.assertNotIn(pages[0],str(proof))
        for bad in [pages[::-1],pages[:1],['']+pages[1:],['其他来源材料不能替换实际原文']+pages[1:]]:
            with self.assertRaises(ValueError):b._pdfproof_check(self.raw,bad,proof)
        with self.assertRaises(ValueError):b._pdfproof_check(self.raw,pages,dict(proof,页数=4))
        with self.assertRaises(ValueError):b._pdfproof_check(self.raw+b' ',pages,proof)

    def test_preflight_rejects_active_and_corrupt_data(self):
        for marker in [b'JS',b'J#53',b'Encrypt',b'OpenAction',b'EmbeddedFiles',b'Launch',b'ObjStm',b'XRef',b'URI']:
            body=self.raw.replace(b'/BaseFont /STSong-Light',b'/'+marker.ljust(22,b' '),1)
            self.path.write_bytes(body)
            self.sha=hashlib.sha256(body).hexdigest()
            with self.subTest(marker=marker),self.assertRaises(ValueError):
                self.call(lambda *a:self.fail('must not execute reader'))
        for unsafe in [self.raw+b'%%EOF',b'%PDF-1.7\n',self.raw[:-9],self.raw.replace(b'/Contents',b'/Not_text')]:
            with self.assertRaises(ValueError):b._pdfproof_passive(unsafe)

    def test_missing_and_untrusted_tool(self):
        target=self.root/('pdftotext.exe' if os.name=='nt' else 'pdftotext')
        target.write_bytes(b'not an executable')
        with patch('subprocess.Popen') as invoke:
            for tool in [target,'pdftotext','/bin/sh','../pdftotext','https://example.gov.cn/bin/pdftotext',
                         None,self.root/'missing'/'pdftotext']:
                with self.assertRaisesRegex(ValueError,'NEW_TOOL'):
                    b._pdfproof_extract(self.root,self.rel,self.sha,tool)
            invoke.assert_not_called()

    def test_changed_evidence(self):
        def swap(exe,raw):
            self.path.write_bytes(raw+b' ')
            return self.output,b'',0
        with self.assertRaises(ValueError):self.call(swap)
        with self.assertRaises(ValueError):
            self.call(lambda *a:self.fail('bad digest must not launch reader'))

    def test_partial_output_and_warning(self):
        for data,warning,code in [
                (self.output,b'',1),(self.output,b'/sensitive/path',0),(self.output[:-1],b'',0),
                (self.output+b'\f',b'',0),(b'\f\f',b'',0),(b'\xff\f\f',b'',0),
                (self.output+b'Data',b'',0),(b'x'*3000001,b'',0)]:
            with self.assertRaises(ValueError) as caught:
                self.call(lambda *a:(data,warning,code))
            self.assertNotIn('sensitive',str(caught.exception))
            self.assertNotIn(str(self.root),str(caught.exception))

    def test_privacy_gate(self):
        private=self.pages+['演示未公开联系方式请核对']
        with self.assertRaisesRegex(ValueError,'NEW_PRIVACY'):
            b._pdfproof_seal(_flate(private),private)

    def test_process_controls(self):
        tool=self.root/'tool'
        with patch.dict(os.environ,{'TOKEN':'do not forward','LD_PRELOAD':'do not forward'}), \
             patch('subprocess.Popen') as spawn:
            proc=spawn.return_value.__enter__.return_value
            proc.stdout=io.BytesIO(self.output)
            proc.stderr=io.BytesIO(b'')
            proc.returncode=0
            self.assertEqual(b._pdfproof_run(tool,self.raw),(self.output,b'',0))
            args=spawn.call_args.args[0]
            opts=spawn.call_args.kwargs
            self.assertEqual(args[0],str(tool))
            self.assertEqual(args[-2:],['-','-'])
            self.assertFalse(opts['shell'])
            self.assertFalse({'TOKEN','LD_PRELOAD','PATH'} & opts['env'].keys())
            self.assertTrue(opts['stdin'].closed)
            self.assertNotIn(str(self.path),args)
            proc.wait.assert_called_once_with(timeout=30)

    def test_timeout_or_output_limit_closes_reader(self):
        for timeout in (True,False):
            with patch('subprocess.Popen') as spawn:
                proc=spawn.return_value.__enter__.return_value
                proc.stdout=io.BytesIO(b'' if timeout else b'x'*3000001)
                proc.stderr=io.BytesIO(b'')
                proc.returncode=0
                if timeout:proc.wait.side_effect=[subprocess.TimeoutExpired('private',30),0]
                with self.assertRaisesRegex(ValueError,'NEW_TOOL'):
                    b._pdfproof_run(self.root/'tool',self.raw)
                proc.kill.assert_called_once_with()
                self.assertTrue(spawn.call_args.kwargs['stdin'].closed)

    def test_real_local_reader_when_available(self):
        # No search of PATH, downloaded binary or system package installation.
        tool=Path('/usr/bin/pdftotext')
        if os.name=='nt' or not tool.is_file() or tool.is_symlink():return
        self.assertEqual(b._pdfproof_extract(self.root,self.rel,self.sha,tool),self.pages)


if __name__=='__main__':unittest.main()
