import base64
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'parkeerhulp'))
from diagnostics import Diagnostics


def response(data):
    ctx = MagicMock()
    r = ctx.__aenter__.return_value
    r.status = 200
    r.json.return_value = data
    return ctx


class Export(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.d = Diagnostics(dict(github_repo='a/b', github_token='SECRET'))
        self.http = MagicMock()

    async def test_private(self):
        self.http.get.side_effect = [response(dict(private=True,full_name='a/b')),response(dict(sha='old'))]
        self.http.put.return_value = response({})
        self.d.add('plate:personal')
        self.d.add('rit')
        await self.d.upload(self.http)
        call = self.http.put.call_args.kwargs
        self.assertFalse(call['allow_redirects'])
        self.assertEqual(call['json']['sha'],'old')
        rows = base64.b64decode(call['json']['content']).decode().splitlines()
        self.assertEqual([x.split()[1:] for x in rows],[['proef'],['rit']])

    async def test_refuse(self):
        for private, name in [(False,'a/b'),(True,'other/repo')]:
            self.http.get.return_value = response(dict(private=private,full_name=name))
            with self.assertRaises(PermissionError):
                await self.d.upload(self.http)
        self.http.put.assert_not_called()

    async def test_disabled_and_bound(self):
        disabled = Diagnostics({})
        disabled.add('rit')
        self.assertFalse(disabled.dirty.is_set())
        for _ in range(220):
            self.d.add('rit')
        self.assertEqual(len(self.d.rows),200)
