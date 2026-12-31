"""Offline tests for the shared CSV interchange."""
import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'src/low-altitude-policy/scripts/batch.py'
SPEC = importlib.util.spec_from_file_location('batch_sheet', SCRIPT)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class SheetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'board.csv'
        self.row = {'记录号':'A01','轮次':2,'证据':'https://example.test/path?a=1&b=2',
                    '任务内容':'核对, "公告"', '数据':'{"地区":"示例省/示例市","页":[1,2]}', '结果':None}

    def test_roundtrip(self):
        batch.board_write(self.path,[self.row])
        raw = self.path.read_bytes()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(raw.count(b'\r\n'),2)
        expected = {**dict.fromkeys(batch.BOARD_FIELDS,''),**self.row,'轮次':'2','结果':''}
        self.assertEqual(batch.board_read(self.path),[expected])
        with self.assertRaises(FileExistsError):
            batch.board_write(self.path,[])
        self.assertEqual(raw,self.path.read_bytes())
        self.path.write_bytes(raw[3:].replace(b'\r\n',b'\n'))
        self.assertEqual(batch.board_read(self.path),[expected])

    def test_invalid_rows_fail_before_create(self):
        for bad in ([{}],[{'记录号':' a'}],[self.row,self.row],[dict(self.row,扩展='1')],
                    [dict(self.row,数据={})],[dict(self.row,任务内容='😀'*16384)],
                    [dict.fromkeys(batch.BOARD_FIELDS[:6], '甲'*10000)]):
            with self.assertRaises(ValueError):
                batch.board_write(self.path,bad)
            self.assertFalse(self.path.exists())

    def test_untrusted_cells_both_directions(self):
        bad = [('评语',s) for s in ('=1','　＋2','-3','@SUM','x\t1','x\ry','x\ny','\u200b=1',
                                    'file:///x',r'X:\demo\fixture','/home/a','../x','https://' + 'a:b@example.test',
                                    'https://example.test/?%74oken=1','Bearer abc')]
        bad.extend(('数据',s) for s in ('{','{"a":1,"a":2}','[NaN]','[1e999]',r'{"a":"\u000d"}',
                                      r'{"\u0074oken":1}',json.dumps({'嵌套':['C:/test']})))
        for field,s in bad:
            with self.subTest(field=field,value=s):
                row = {'记录号':'A01',field:s}
                with self.assertRaises(ValueError):
                    batch.board_write(self.path,[row])
                with self.path.open('w',encoding='utf-8',newline='') as f:
                    writer = csv.DictWriter(f,batch.BOARD_FIELDS)
                    writer.writeheader()
                    writer.writerow(row)
                with self.assertRaises(ValueError):
                    batch.board_read(self.path)
                self.path.unlink()

    def test_invalid_input_layout(self):
        batch.board_write(self.path,[self.row])
        header,line = self.path.read_bytes().splitlines()
        for raw in (b'',b'\xff',header+b',x',header+b'\r',header+b'\n'+line+b',x',header+b'\n1,2',
                    header+b'\n'+line+b'\n'+line,header+b'\n"bad', header+b'\n'+b'x'*131073):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                batch.board_read(self.path)


if __name__ == '__main__':
    unittest.main()
