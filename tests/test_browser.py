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

HTML = """<style>button{background:#084bd9}</style><button id="open">Parkeeractie starten</button><main></main>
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
                    <button style="background:#084bd9" type="button" onclick="window.booked=true">Parkeeractie starten</button></form>""")
                @asynccontextmanager
                async def dashboard(_cfg):
                    yield page
                with patch.object(portal, 'dashboard', dashboard):
                    await portal.parking({}, 'start', '12AB34', '5555')
                    self.assertIsNone(await page.evaluate('window.booked'))
            finally:
                await browser.close()

    async def test_click_tile_and_both_choices(self):
        html = """<section id="welcome"><h1>Welkom bij Stadsparkeren!</h1>
        <div onclick="welcome.hidden=true; details.hidden=false">Parkeeractie starten →</div></section>
        <main id="details" hidden><h1>Parkeeractie starten</h1>
        <input id="zone" placeholder="Zone plaats, nummer" oninput="choices.hidden=false">
        <div hidden id="choices">
          <div onclick="window.wrong=true"><span>236010</span> TA 19</div>
          <div onclick="zone.value='36010, 36010'; choices.hidden=true; window.zoneClicked=true">
          <span>36010</span> <span>36010</span></div>
        </div>
        <div id="car" onclick="cars.hidden=false">Kenteken selecteren</div>
        <div hidden id="cars"><div>Gast aanmelden</div>
          <div onclick="car.textContent='12-AB-34'; cars.hidden=true; start.style.background='#0749da'; window.plateClicked=true">
          <span>12-AB-34</span> Auto</div></div>
        <button id="start" style="background:#ccc" onclick="window.booked=true">Parkeeractie starten</button>
        <button>+ Stop tijd</button></main>"""
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=os.environ['CHROMIUM_BIN'], args=['--no-sandbox'])
            try:
                page = await browser.new_page()
                await page.set_content(html)
                await portal.dashboard_ready(page, 500)
                @asynccontextmanager
                async def dashboard(_cfg):
                    yield page
                with patch.object(portal, 'dashboard', dashboard):
                    await portal.parking({}, 'start', '12AB34', '36010')
                self.assertEqual(await page.evaluate('[!!window.zoneClicked, !!window.plateClicked, !!window.wrong, !!window.booked]'),
                                 [True, True, False, False])
                await page.set_content(html.replace("zone.value='36010, 36010'", "zone.value='236010, TA 19'"))
                with patch.object(portal, 'dashboard', dashboard):
                    with self.assertRaisesRegex(portal.PortalError, 'gekozen zone'):
                        await portal.parking({}, 'start', '12AB34', '36010', True)
                self.assertIsNone(await page.evaluate('window.booked'))
                await page.eval_on_selector('#start', "e => e.style.background='#ccc'")
                self.assertFalse(await portal.check_submit(page.locator('#start')))
            finally:
                await browser.close()

    async def test_guest_registration(self):
        html = """<label>Zone<select><option>36030</option></select></label>
        <div id="picker" onclick="menu.hidden=false">Kenteken selecteren</div>
        <div id="menu" hidden>
          <div onclick="menu.hidden=true; picker.textContent='Gast'; guest.hidden=false; window.guestClicked=true">
            <span>GAST</span><span>Gast aanmelden</span></div>
          <div onclick="menu.hidden=true; picker.textContent='12-AB-34'; start.disabled=false"><span>12-AB-34</span> Auto</div>
        </div>
        <section id="guest" hidden oninput="start.disabled=!(person.value && registration.value && description.value)">
          <h3>Gast aanmelden</h3>
          <div><span>Naam</span><input id="person"></div>
          <div><span>Kenteken</span><input id="registration"></div>
          <div><span>Beschrijving</span><input id="description"></div>
        </section>
        <button id="start" disabled style="background:#0749da" onclick="window.booked=true">Parkeeractie starten</button>"""
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=os.environ['CHROMIUM_BIN'], args=['--no-sandbox'])
            try:
                page = await browser.new_page()
                page.set_default_timeout(700)
                @asynccontextmanager
                async def dashboard(_cfg):
                    await page.set_content(html)
                    yield page
                with patch.object(portal, 'dashboard', dashboard):
                    cfg = dict(gastnaam='Testpersoon')
                    await portal.parking(cfg, 'start', '12AB34', '36030')
                    self.assertIsNone(await page.evaluate('window.guestClicked'))
                    with self.assertRaisesRegex(portal.PortalError, 'gastnaam'):
                        await portal.parking({}, 'start', '98XY76', '36030')
                    self.assertIsNone(await page.evaluate('window.guestClicked'))
                    result = await portal.parking(cfg, 'start', '98XY76', '36030')
                    self.assertEqual(result, 'gast')
                    self.assertEqual(await page.evaluate('[person.value,registration.value,description.value]'),
                                     ['Testpersoon','98XY76','Parkeerhulp'])
                    self.assertIsNone(await page.evaluate('window.booked'))
            finally:
                await browser.close()
