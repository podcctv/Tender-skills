"""Only synthetic artifact-library logs. Preserve raw bytes, isolate a unique transfer."""
import hashlib
import json
import unittest

import test_conversion_receipt as receipt
import test_web_role as role


class OriginalLogTests(unittest.TestCase):
    def setUp(self):
        self.f = f = receipt.Receipt()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.other = dict(nodeId='elsewhere', requestId='another-request', status='uploaded',
                          path='other/report.pdf', size=f.size)

    def test_arrays_maps_and_metadata(self):
        f, other = self.f, self.other
        for log in (
            [other, f.valid],
            [f.valid, other],
            {'version': 2, 'library': {'artifacts': [other, f.valid]}, 'tags': ['one', 'two']},
            {'records': {'other/report.pdf': other, str(f.source).replace('/', '\\'): f.record}},
            {'library': {f.stage: [f.record], 'elsewhere/transfer': {'status': 'failed'}}},
            {'data': {'a': f.valid, 'b': {'nodeId': 'another', 'requestId': 'another-request'}}},
            [dict(status='uploading', localPath='C:\\private\\other.zip'), f.valid],
        ):
            self.assertIs(f.verify(log), True)

    def test_never_accept_shared_identity(self):
        f, other = self.f, self.other
        for conflict in (f.valid, dict(other, nodeId=f.record['nodeId']), dict(other, path=f.stage),
                         dict(other, localFilePath=str(f.source)), dict(other, requestId=f.record['requestId']),
                         dict(other, requestId=' ' + f.record['requestId'] + ' '),
                         dict(other, nodeId=f.record['nodeId'], status='failed'),
                         dict(path=f.stage, status='uploading'), dict(requestId=f.record['requestId']),
                         dict(nodeId='other'), {}, None):
            for rows in ([conflict, f.valid], [f.valid, conflict]):
                f.bad({'library': {'records': rows}})
        f.bad({f.stage: f.record, str(f.source): other})
        f.bad([f.valid, dict(other, path='./' + f.stage)])
        f.bad([f.valid, dict(other, path=f.stage.replace('/', '//'))])

    def test_fields_cannot_be_borrowed(self):
        f = self.f
        for key in f.valid:
            missing = f.valid.copy()
            value = missing.pop(key)
            f.bad([missing, self.other, {key: value}])
            f.bad({'records': [self.other, {key: value, 'info': missing}]})
        f.bad([self.other, dict(f.valid, nodeId=f.record['nodeId'] + '-more')])
        f.bad([self.other, dict(f.valid, path='another/' + f.stage)])
        f.bad([self.other, dict(f.valid, size=True)])
        f.bad([self.other, dict(f.valid, status='success')])
        f.bad([self.other, dict(f.valid, requestId=' ')])
        f.bad([self.other, json.dumps(f.valid)])
        f.bad({f.stage: {'unrelated': f.record}, 'other': self.other})

    def test_complete_original_hash_even_when_target_unchanged(self):
        f = self.f
        rows = [self.other, f.valid]
        raw = json.dumps(rows, ensure_ascii=False, indent=4).encode('utf-8-sig')
        full = hashlib.sha256(raw).hexdigest()
        self.assertTrue(f.verify(raw, expected_sha=full))
        f.bad(raw, expected_sha=hashlib.sha256(json.dumps(f.valid).encode()).hexdigest())
        f.bad(raw.replace(b'elsewhere', b'elsewherE'), expected_sha=full)
        f.bad(raw.lstrip(b'\xef\xbb\xbf'), expected_sha=full)
        f.bad(raw.replace(b'"elsewhere"', b'"elsewhere","nodeId":"extra"'))

    def test_isolate_preserves_complete_hash_and_privacy(self):
        fixture = role.ChangedRole()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        c = fixture.scenario()
        path = fixture.logs / 'receipt.json'
        raw = json.dumps({'artifacts': [fixture.receipt, self.other]}, indent=4).encode('utf-8-sig')
        path.write_bytes(raw)
        role.cli.save(fixture.logs / 'verify.json', {**fixture.proof, '原上传回执摘要': role.sha(raw)})
        result = c.call('isolate', *fixture.isolate)
        self.assertEqual(result['网页派生']['凭据摘要'], role.sha(raw))
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(fixture.ticket.read_bytes(), fixture.before)
        self.assertFalse(result['允许上传'] or result['已登记原件'])
        for token in ('another-request', 'unique-request', 'other/report.pdf', str(c.folder)):
            self.assertNotIn(token, str(result))
