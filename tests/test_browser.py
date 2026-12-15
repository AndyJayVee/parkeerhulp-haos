"""Gebruik een lokale Chromium voor de gesimuleerde webportaaltest."""
import os
import re
import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch
from playwright.async_api import async_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'parkeerhulp'))
import portal

HTML = """<button id="open">Parkeeractie starten</button><main></main>
<script>
let main=document.querySelector('main');
function dashboard(){
document.querySelector('#open').hidden=false;
main.innerHTML=localStorage.active ? '<table><tr><td>12-AB-34</td><td>5555</td><td>10:23</td><td><button onclick="confirmStop()">Stop tijd</button></td></tr></table>' : '';}
document.querySelector('#open').onclick=()=>{
document.querySelector('#open').hidden=true;
main.innerHTML='<label>Locatie<select><option>kies</option><option value="5555">5555 straat</option></select></label><label>Kenteken<select><option>kies</option><option value="12AB34">12-AB-34</option></select></label><button onclick="start()">Parkeeractie starten</button>';};
function start(){
if(document.querySelectorAll('select')[0].value==='5555' && document.querySelectorAll('select')[1].value==='12AB34')localStorage.active='yes';dashboard();}
function confirmStop(){main.insertAdjacentHTML('beforeend','<section role="dialog"><button onclick="stopNow()">Bevestigen</button></section>');}
function stopNow(){localStorage.removeItem('active');dashboard();}
dashboard();
</script>"""

@unittest.skipUnless(os.environ.get('CHROMIUM_BIN'),'Stel CHROMIUM_BIN in voor de browsertest')
class Browser(unittest.IsolatedAsyncioTestCase):
    async def test_preview_start_stop(self):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=os.environ['CHROMIUM_BIN'], args=['--no-sandbox'])
            try:
                page = await browser.new_page()
                await page.route('https://test.invalid/**',lambda r:r.fulfill(body=HTML,content_type='text/html'))
                @asynccontextmanager
                async def dashboard(_cfg):
                    await page.goto('https://test.invalid/')
                    yield page
                with patch.object(portal,'dashboard',dashboard):
                    await portal.parking({},'start','12AB34','5555')
                    self.assertIsNone(await page.evaluate('localStorage.getItem("active")'))
                    marker = await portal.parking({},'start','12AB34','5555',True)
                    self.assertEqual(marker,'10:23')
                    with self.assertRaises(ValueError):
                        await portal.parking({},'stop','12AB34','5555',True,'09:00')
                    self.assertEqual(await page.evaluate('localStorage.active'),'yes')
                    await portal.parking({},'stop','12AB34','5555',True,marker)
                    self.assertIsNone(await page.evaluate('localStorage.getItem("active")'))
            finally:
                await browser.close()

    async def test_login_stages(self):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=os.environ['CHROMIUM_BIN'], args=['--no-sandbox'])
            try:
                page = await browser.new_page()
                html = """<input type=text><input type=password>
                <button onclick="document.body.innerHTML='<button>Parkeeractie starten</button>'">Inloggen</button>"""
                await page.route('https://mijn.stadsparkeren.nl/**',
                                 lambda r: r.fulfill(body=html, content_type='text/html'))
                await portal.login(page, dict(gebruikersnaam='test', wachtwoord='voorbeeld'))
                self.assertEqual(await page.locator('button').inner_text(), 'Parkeeractie starten')
            finally:
                await browser.close()

    async def test_timeout_redacted(self):
        with self.assertRaises(portal.PortalError) as failure:
            with portal.step('Kenteken selecteren'):
                raise portal.BrowserTimeout('privé-inhoud')
        self.assertEqual(str(failure.exception), 'Kenteken selecteren · wachttijd verstreken')

    async def test_dashboard_variants(self):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=os.environ['CHROMIUM_BIN'], args=['--no-sandbox'])
            try:
                page = await browser.new_page()
                for caption in ['<button>add <span>Parkeeractie starten</span></button>',
                                '<button aria-label="Parkeeractie starten">+</button>']:
                    await page.set_content(caption)
                    await portal.dashboard_ready(page, 500)
                    self.assertEqual(await portal.start_controls(page).count(), 1)
                for html, hint in [('<input type=password>', 'Inlogscherm'),
                                   ('<input autocomplete=one-time-code>', 'verificatie'),
                                   ('<h1>Dashboard</h1>', 'startknop ontbreekt'),
                                   ('<dialog open>Welkom</dialog>', 'Dialoogvenster')]:
                    await page.set_content(html)
                    with self.assertRaisesRegex(portal.PortalError, hint):
                        await portal.dashboard_ready(page, 50)
                await page.set_content("""<form><label>Zone<select><option value="5555">5555</option></select></label>
                    <label>Kenteken<select><option value="12AB34">12AB34</option></select></label>
                    <button type="button" onclick="window.booked=true">Parkeeractie starten</button></form>""")
                @asynccontextmanager
                async def dashboard(_cfg):
                    yield page
                with patch.object(portal, 'dashboard', dashboard):
                    await portal.parking({}, 'start', '12AB34', '5555')
                    self.assertIsNone(await page.evaluate('window.booked'))
            finally:
                await browser.close()
