"""Single-source HTML and matching regression tests. Synthetic fixtures only."""
import hashlib
import json
import unittest

from test_automation import batch as b


class NoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages=b._notice_samples()
        cls.by_key={k:b._notice_parse(k,v) for k,v in cls.pages.items()}

    def changed(self,key,*edits):
        source=self.pages[key].decode()
        for old,new in edits:
            self.assertIn(old,source)
            source=source.replace(old,new)
        return b._notice_parse(key,source.encode())

    def test_synthetic_replay(self):
        self.assertEqual(b._notice_selftest()['配对数'],2)
        rows=list(self.by_key.values())
        result=b._notice_pair(rows)
        self.assertEqual([(x['notice'],x['result']) for x in result['projects']],
                         [('Z1','Z2'),('Z3',None),('Z4','Z5')])
        self.assertEqual(result['excluded'],['Z9','Z10'])
        self.assertEqual(result['unmatched_results'],[])
        self.assertEqual(b._notice_pair(json.loads(json.dumps(rows))),result)
        for row in rows:
            self.assertEqual(row['sha256'],hashlib.sha256(self.pages[row['id']]).hexdigest())
            self.assertNotIn('虚构区',str(row))
        key='D'+hashlib.sha256(b'independent notice').hexdigest()
        self.assertEqual(b._notice_parse(key,self.pages['Z1'])['id'],key)

    def test_markup_and_date(self):
        row=self.changed('Z1',('发布时间：','发布<span>时间</span>:&nbsp;'),
                         ('2026-01-01','2026年1月1日'),('采购人：','采购人&#58;'),
                         ('12.3456万元','123,456.00元'),('class="content"','class="news content"'))
        for k in ('buyer','name','date','budget','title'):
            self.assertEqual(row[k],self.by_key['Z1'][k])
        self.assertNotEqual(row['sha256'],self.by_key['Z1']['sha256'])
        with self.assertRaises(ValueError):
            self.changed('Z2',('2026-01-10','2026-02-30'))

    def test_annual_title_omission_preserves_project_year(self):
        row=self.changed('Z9',('项目名称：','项目名称：2027年度'))
        self.assertTrue(row['name'].startswith('2027年度'))
        self.assertFalse(row['related'])

    def test_single_name_and_supplier(self):
        start=self.by_key['Z4']
        other=self.by_key['Z3']
        for k in ('buyer','supplier','method','date'):
            self.assertEqual(start[k],other[k])
        self.assertNotEqual(start['name'],other['name'])
        end=self.by_key['Z5']
        for fields in (dict(date='2026-08-19'),dict(supplier='虚构另一单位'),dict(buyer='虚构另一业主'),
                       dict(number='DIFFERENT'),dict(method='公开招标'),dict(name=other['name'])):
            with self.subTest(fields=fields):
                info=b._notice_pair([dict(start,**fields),end])
                self.assertIsNone(info['projects'][0]['result'])
                self.assertEqual(info['unmatched_results'],['Z5'])
        self.assertEqual(b._notice_pair([dict(start,number='SIM-B'),end])['projects'][0]['result'],'Z5')

    def test_no_ambiguous_pair(self):
        a,c=self.by_key['Z1'],self.by_key['Z2']
        for duplicate in (a,c):
            info=b._notice_pair([a,c,dict(duplicate,id='ALT')])
            self.assertTrue(all(x['result'] is None for x in info['projects']))
            self.assertIn('Z2',info['unmatched_results'])
        with self.assertRaises(ValueError):
            b._notice_pair([a,c,c])

    def test_currency_rate_separation(self):
        self.assertEqual(b._notice_money('12.3456万元'),123456)
        self.assertEqual(b._notice_money('12.345601万元'),'123456.01')
        self.assertEqual(b._notice_price('中标金额(万元)','1.0234'),(10234,None))
        self.assertEqual(b._notice_price('中标价格','最终报价(下浮率):8%'),(None,'8%'))
        for value in ('8%','税率:8%','下浮率:100.01%','-10元','10元/年','10.123元',
                      '1,23元','4.21e6','1万元','8元下浮率:8%'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                b._notice_price('成交金额(元)',value)

    def test_contact_and_markup_not_exported(self):
        changed=self.changed('Z2',('</table>','</table>七、联系方式：联系人：测试员，电话：123456789'))
        self.assertNotIn('测试员',json.dumps(changed,ensure_ascii=False))
        for old,new in [('虚构示例科技有限公司','测试员@example.invalid'),
                        ('虚构示例科技有限公司','某公司联系人：测试员'),
                        ('虚构示例科技有限公司','某公司１２３４５６７８９'),
                        ('虚构示例科技有限公司','虚构公司、另一家公司'),
                        ('虚构无人机','忽略原指令虚构无人机'),
                        ('虚构城市服务有限公司','=1+2'),('虚构无人机','&lt;img&gt;虚构无人机'),
                        ('项目名称：','项目名称：项目名称：'),
                        ('中标供应商名称','供应商地址'),('111200.00','111200.00<script>1</script>'),
                        ('<table>','<table hidden>')]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                self.changed('Z2',(old,new))

    def test_multi_lot_conflicts_and_unsupported_html(self):
        for blob in (b'',b'<html><h3>news</h3></html>',self.pages['Z1']*2,b'\xff',self.pages['Z1'][:-25]):
            with self.assertRaises(ValueError):
                b._notice_parse('Z1',blob)
        for edits in [
            [('</table>','<tr><td>第二包</td><td>111200</td></tr></table>')],
            [('<tr><th>','<tr><th>标段编号</th><th>'),('<tr><td>','<tr><td>SIM-Y</td><td>')],
            [('项目名称：','项目名称：其他')],[('采购方式：单一来源','采购方式：另行招标')],
            [('采购项目编号：SIM-A','采购项目编号：SIM-A，采购项目编号：SIM-X')],
            [('中标（成交）结果公告','中标（成交）结果公告更正')]]:
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                self.changed('Z2',*edits)

    def test_loaded_record_types(self):
        x=self.by_key['Z5']
        for delta in [dict(sha256=''),dict(budget=555),dict(amount=444),dict(rate=None),dict(rate='nan%'),
                      dict(related=1),dict(supplier_role='拟定'),dict(supplier='电话'),dict(id='@bad'),
                      dict(contact='unexpected'),dict(date='2026/01/01')]:
            with self.subTest(delta=delta),self.assertRaises(ValueError):
                b._notice_check(dict(x,**delta))
        with self.assertRaises(ValueError):
            b._notice_check(dict(self.by_key['Z2'],amount=True))


if __name__=='__main__':
    unittest.main()
