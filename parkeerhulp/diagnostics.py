"""Export only predefined events, never raw logs or notification contents."""
import asyncio
import base64
import logging
import re
from collections import deque
from datetime import datetime, timezone
import aiohttp

EVENTS = set("""activiteit_aanwezig activiteit_onbeschikbaar voertuig bewegingsvraag startvraag start_bevestigd live proef verbonden verbinding_onderbroken handshake_mislukt
verbinding gps gpsplek gpsmodus los reden gpsfout rit wacht sensor locatie gps_onvoldoende
afstand_onvoldoende uitzondering aankomst gps_ontbreekt garage straat vraag
garagekaart_onbereikbaar zone_onzeker startpoging start_ok start_onzeker
stoppoging stop_ok stop_onzeker vraag_verzonden portaalproef_ok portaalproef_fout""".split())
EVENTS.update("voorspelling_" + x for x in ("auto","ov","onbekend"))
EVENTS.update("feedback_" + x + "_" + y for x in ("auto","ov","onbekend") for y in ("auto","ov","anders"))
EVENTS.add("ov_vijf")
log = logging.getLogger('diagnose')


class Diagnostics:
    def __init__(self, cfg):
        self.repo = cfg.get('github_repo') or ''
        self.token = cfg.get('github_token') or ''
        self.rows = deque(maxlen=200)
        self.dirty = asyncio.Event()
        self.add('live' if cfg.get('live') else 'proef')

    def add(self, event):
        if self.token and event in EVENTS:
            self.rows.append(datetime.now(timezone.utc).isoformat(timespec='milliseconds') + ' ' + event)
            self.dirty.set()

    async def upload(self, http):
        if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*', self.repo):
            raise ValueError()
        url = 'https://api.github.com/repos/' + self.repo
        opts = dict(headers={'Authorization': 'Bearer ' + self.token}, allow_redirects=False)
        async with http.get(url, **opts) as response:
            if response.status != 200:
                raise PermissionError()
            meta = await response.json()
            if meta.get('private') is not True or meta.get('full_name','').lower() != self.repo.lower():
                raise PermissionError()
        url += '/contents/parkeerhulp/diagnose.log'
        payload = dict(message='Parkeerhulp diagnose', content=base64.b64encode(
            ('\n'.join(self.rows)+'\n').encode()).decode())
        async with http.get(url, **opts) as response:
            if response.status == 200:
                payload['sha'] = (await response.json())['sha']
            elif response.status != 404:
                raise PermissionError()
        async with http.put(url, json=payload, **opts) as response:
            if response.status not in (200, 201):
                raise PermissionError()

    async def run(self):
        if not self.token:
            return
        delay = 30
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
            while True:
                await self.dirty.wait()
                await asyncio.sleep(delay)
                self.dirty.clear()
                try:
                    await self.upload(http)
                    delay = 30
                    log.info('Privélog bijgewerkt.')
                except Exception:
                    log.warning('Privélog mislukt. Controleer privérepo, token en schrijfrechten.')
                    self.dirty.set()
                    delay = min(delay * 2, 900)
