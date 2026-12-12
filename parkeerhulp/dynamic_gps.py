"""Vraag Android om tijdelijke hoge nauwkeurigheid tijdens een mogelijke rit."""
import asyncio
import logging
import time

from engine import distance, location

log = logging.getLogger('parkeren')


class DynamicGPS:
    def __init__(self, app):
        self.app = app
        self.enabled = app.cfg.get('dynamische_gps', False)
        self.interval = None
        self.previous = None
        self.retry_after = 0

    async def send(self, message, **data):
        payload = dict(message=message, data=dict(priority='high', ttl=0, **data))
        try:
            route = '/services/notify/' + self.app.cfg['notify_service']
            await asyncio.wait_for(self.app.api(route, payload), timeout=4)
            return True
        except Exception as error:
            log.warning('Gps-opdracht mislukt (%s)', type(error).__name__)
            await self.app.diagnose('gpsmodus', 'Gps-opdracht mislukt. Controleer de Companion-app.')
            self.retry_after = time.monotonic() + 30
            return False

    async def set_interval(self, seconds):
        if self.interval == seconds or time.monotonic() < self.retry_after:
            return
        if not self.app.db.get('gps_owned'):
            self.app.db['gps_owned'] = True
            self.app.save()
        if not await self.send('command_high_accuracy_mode', command='high_accuracy_set_update_interval',
                               high_accuracy_update_interval=seconds):
            return
        if self.interval is None:
            if not await self.send('command_high_accuracy_mode', command='turn_on'):
                return
        self.interval = seconds
        await self.app.diagnose('gpsmodus', f'Hoge gps-nauwkeurigheid aangevraagd · elke {seconds} s.')

    async def sync(self):
        if time.monotonic() >= self.retry_after:
            self.retry_after = 0
        if self.enabled and self.app.rides:
            if self.interval is None:
                await self.set_interval(30)
            return
        self.previous = None
        self.interval = None
        if not self.app.db.get('gps_owned'):
            return
        if await self.send('command_high_accuracy_mode', command='turn_off'):
            self.app.db.pop('gps_owned', None)
            self.app.save()
            self.retry_after = 0
            await self.app.diagnose('gpsmodus', 'Normale gps-modus aangevraagd.')

    async def sample(self, fix):
        if not self.enabled or not self.app.rides:
            return
        previous = self.previous
        if previous and fix['ts'] <= previous['ts']:
            return
        self.previous = fix
        if self.interval is None:
            await self.sync()
        if not previous or not any(r['driven'] for r in self.app.rides.values()):
            return
        elapsed = fix['ts'] - previous['ts']
        if not 4 <= elapsed <= 90:
            return
        speed = distance(previous, fix) / elapsed
        if speed < 4:
            await self.set_interval(5)
        elif speed > 7 and distance(previous, fix) > previous['acc'] + fix['acc']:
            await self.set_interval(30)

    async def arrival(self, last):
        if not self.enabled:
            return last
        requested = time.time()
        if not await self.send('request_location_update'):
            return last
        await self.app.diagnose('gpsplek', 'Extra gps-meting voor de parkeerplek aangevraagd.')
        # De websocket verwerkt de nieuwe meting pas na deze gebeurtenis.
        for _ in range(3):
            await asyncio.sleep(2)
            try:
                state = await asyncio.wait_for(self.app.api('/states/' + self.app.cfg['tracker']), timeout=3)
                fresh = location(state)
            except Exception as error:
                log.warning('Parkeerlocatie opvragen mislukt (%s)', type(error).__name__)
                break
            if fresh and requested <= fresh['ts'] <= time.time() + 1 and (not last or fresh['ts'] > last['ts']):
                return fresh
        await self.app.diagnose('gpsplek', 'Geen nieuwe bruikbare meting. Laatste ritlocatie controleren.')
        return last
