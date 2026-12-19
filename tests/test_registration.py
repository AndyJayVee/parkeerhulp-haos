import os
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from playwright.async_api import async_playwright

import test_parking
from registration import make_webapp


class Registration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await test_parking.Flow.asyncSetUp(self)
        self.a.ui_url = '/app/test_parkeerhulp'
        self.a.cfg['notify_service'] = 'mobile_app_test'
        await test_parking.Flow.arrive(self)
        self.pending = self.a.db['pending']
        self.pending['excluded'] = True
        self.client = TestClient(TestServer(make_webapp(self.a)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def ingress(self):
        return patch.object(web.Request, 'remote', '172.30.32.2')

    async def test_private(self):
        self.assertEqual((await self.client.get('/')).status, 403)

    async def test_notification_link(self):
        del self.a.notify
        await self.a.vehicle(self.pending)
        payload = self.a.api.await_args.args[1]
        self.assertEqual(payload['data']['clickAction'], self.a.ui_url)
        self.assertEqual(payload['data']['actions'][0]['behavior'], 'textInput')

    async def test_old_question_and_ignore(self):
        with self.ingress():
            data = dict(question='old', choice='ignore')
            self.assertEqual((await self.client.post('/', data=data)).status, 409)
            self.assertNotIn(self.mac, self.a.db['cars'])
            data['question'] = self.pending['id']
            result = await self.client.post('/', data=data)
            self.assertIn('Apparaat genegeerd', await result.text())
            self.assertIsNone(self.a.db['cars'][self.mac])
            self.assertEqual((await self.client.post('/', data=data)).status, 409)

    async def test_temporary(self):
        self.pending['mac'] = 'android_auto'
        with self.ingress():
            response = await self.client.post('/', data=dict(question=self.pending['id'], plate='12ab34'))
            self.assertIn('voor deze rit ontvangen', await response.text())
            self.assertFalse(self.a.db['cars'])

    @unittest.skipUnless(os.getenv('CHROMIUM_BIN'), 'Chromium vereist')
    async def test_mobile(self):
        with self.ingress():
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(executable_path=os.environ['CHROMIUM_BIN'], args=['--no-sandbox'])
                try:
                    page = await browser.new_page(viewport={'width':360,'height':740})
                    await page.goto(str(self.client.make_url('/')))
                    self.assertIn('Tesla', await page.inner_text('body'))
                    self.assertTrue(await page.evaluate('document.body.scrollWidth <= innerWidth'))
                    await page.fill('#plate','123')
                    self.a.connected=True
                    await page.wait_for_selector('text=Kentekenvraag actief',timeout=8000)
                    self.assertEqual(await page.input_value('#plate'),'123')
                    await page.click('text=Opslaan')
                    await page.wait_for_selector('text=Gebruik zes')
                    await page.fill('#plate','12-ab-34')
                    await page.click('text=Opslaan')
                    await page.wait_for_selector('text=Kenteken opgeslagen')
                    self.assertEqual(self.a.db['cars'][self.mac],'12AB34')
                    self.assertTrue(any('Kenteken opgeslagen' in call.args[0] for call in self.a.notify.await_args_list))
                finally:
                    await browser.close()
