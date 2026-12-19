import asyncio
import json
import logging
import os
import re
import secrets
import signal
import time
from pathlib import Path
import aiohttp

from diagnostics import Diagnostics
from dashboard import phase
from transit import Transit, prediction
from garage import GarageMap, classify, garage_examples
from dynamic_gps import DynamicGPS
from engine import devices, location, moved, plate
from portal import PortalError, parking
from registration import app_url, start_ui, registration_pending
from zones import resolve

AA = 'android_auto'
MOTION = 'activity'
BASE = 'http://supervisor/core/api'
STORE = Path('/data/parkeren.json')
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
log = logging.getLogger('parkeren')


class App:
    def __init__(self, http, options, path=STORE):
        self.http, self.cfg, self.path = http, options, path
        self.diag = Diagnostics(options)
        self.auth = {'Authorization': 'Bearer ' + os.environ.get('SUPERVISOR_TOKEN', '')}
        self.db = json.loads(path.read_text()) if path.exists() else dict(cars={}, active=None, pending=None)
        suggested = options['bluetooth_sensor'].removeprefix('sensor.').removesuffix('_bluetooth_connection')
        self.aa_sensor = options.get('android_auto_sensor') or f'binary_sensor.{suggested}_android_auto'
        self.activity_sensor = options.get('activiteit_sensor') or f'sensor.{suggested}_detected_activity'
        self.reminder = None
        self.transit = Transit()
        self.connected = False
        self.phase = self.last_result = None
        self.activity_status = 'Onbekend'
        self.aa_online = False
        self.aa_known = set()
        self.depart_choice = None
        self.depart_plate = None
        self.event_lock = asyncio.Lock()
        self.ui_url = None
        self.dynamic = DynamicGPS(self)
        self.gps_warning = False
        self.garages = GarageMap()
        self.rides, self.bt, self.fix = {}, None, None
        self.bt_available = True

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w') as f:
            json.dump(self.db, f)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.path)

    async def api(self, route, payload=None):
        async with self.http.request('GET' if payload is None else 'POST', BASE + route, headers=self.auth, json=payload) as r:
            r.raise_for_status()
            return await r.json()

    async def notify(self, message, actions=None, tag='parkeerhulp'):
        log.info('Telefoonmelding: %s', 'vraag' if actions else 'status')
        data = dict(tag=tag, priority='high', ttl=0)
        if actions:
            data['actions'] = actions
            if tag == 'parkeerhulp-ov':
                data['timeout'] = 600
            if tag == 'parkeerhulp-vraag' and not (self.db.get('pending') or {}).get('excluded'):
                data.update(channel='alarm_stream', importance='high', vibrationPattern='100,400,150,400',
                            visibility='private', timeout=600)
            if tag == 'parkeerhulp-vraag' and registration_pending(self.db['pending']) and self.ui_url:
                data['clickAction'] = self.ui_url
                message += ' Tik op deze melding om het kenteken in te vullen.'
        await self.api('/services/notify/' + self.cfg['notify_service'], dict(title='Parkeerhulp', message=message, data=data))
        if actions:
            self.diag.add('vraag_verzonden')

    async def diagnose(self, stage, message):
        event = stage
        for fragment, code in [('te weinig recente', 'gps_onvoldoende'), ('onvoldoende verplaatsing', 'afstand_onvoldoende'),
                               ('een uitzondering', 'uitzondering'), ('Parkeerlocatie controleren', 'aankomst')]:
            if fragment in message:
                event = code
                break
        self.diag.add(event)
        log.info('Ritdiagnose · %s', message)
        if self.cfg['live']:
            return
        try:
            await asyncio.wait_for(self.notify('Proef · ' + message, tag='rit-' + stage), timeout=3)
        except Exception as error:
            log.warning('Diagnosemelding mislukt (%s)', type(error).__name__)

    async def begin_ride(self, key):
        first_connection = not self.rides
        ride = self.new_ride()
        self.rides[key] = ride
        if first_connection:
            self.dynamic.previous = ride["first"]
            await self.dynamic.sync()
        source = {AA:'Android Auto', MOTION:'Bewegingssensor'}.get(key, 'Bluetooth-apparaat')
        await self.diagnose('verbinding', source + ' verbonden.')
        if first_connection:
            self.gps_warning = False
        if first_connection and ride['first']:
            await self.gps_received(ride['first'])

    async def gps_received(self, fix):
        await self.diagnose('gps', f"Gps ontvangen, nauwkeurigheid {fix['acc']:.0f} m.")

    async def disconnected(self, source, ride):
        await self.diagnose('los', source + ' losgekoppeld.')
        if ride['driven']:
            return
        if ride['first'] is None or ride['first']['ts'] == ride['last']['ts']:
            reason = 'te weinig recente gps-metingen met een nauwkeurigheid van 45 m of beter'
        else:
            reason = 'onvoldoende verplaatsing voor de ritdrempel van 250 m plus gps-marges'
        await self.diagnose('reden', source + ' · Rit overgeslagen wegens ' + reason + '.')

    async def ask(self, p, title, labels):
        self.phase = None
        p['choices'] = labels
        self.save()
        actions = []
        for i, (caption, meaning) in enumerate(labels):
            item = dict(title=caption, action=f"PK_{p['id']}_{i}")
            if meaning in ('type', 'zone'):
                item['behavior'] = 'textInput'
            actions.append(item)
        p_id = p['id']
        if self.reminder:
            self.reminder.cancel()
        if not p.get('excluded'):
            self.reminder = asyncio.get_running_loop().call_later(
                60, lambda: asyncio.create_task(self.remind(p, p_id, title, actions)))
        await self.notify(title, actions, 'parkeerhulp-vraag')

    async def remind(self, p, ident, title, actions):
        async with self.event_lock:
            if (self.db['pending'] is not p or p['id'] != ident or self.db['active']
                    or self.aa_online or time.time()-p['created'] > 600):
                return
            try:
                await self.notify('Herinnering · ' + title, actions, 'parkeerhulp-vraag')
            except Exception:
                log.warning('Herinnering niet bezorgd.')

    def ov_feedback(self, p, actual):
        if p.get('counted') or not self.cfg.get('ov_herkenning', True):
            return False
        p['counted'] = True
        key = p.get('prediction', 'auto') + '_' + actual
        stats = self.db.setdefault('ov_stats', {})
        stats[key] = stats.get(key, 0) + 1
        self.diag.add('feedback_' + key)
        if self.db.get('survey', {}).get('trip') == p.get('trip'):
            self.db.pop('survey', None)
        if key == 'ov_ov' and stats[key] == 5:
            self.diag.add('ov_vijf')
            return True
        return False

    async def survey(self, trip):
        count = self.db.get('ov_stats', {}).get('ov_ov', 0)
        if count >= 5:
            return
        self.db['survey'] = dict(trip=trip, prediction='ov', created=time.time())
        self.save()
        choices = [dict(title=name, action=f'OV_{trip}_{code}') for name, code in
                   [('Ja, ov','ov'), ('Nee, auto','auto'), ('Anders','anders')]]
        try:
            await self.notify(f'Was dit een ov-rit? {count}/5 bevestigd. Parkeren regel je apart.',
                              choices, 'parkeerhulp-ov')
        except Exception:
            log.warning('Ov-vraag niet verzonden.')

    async def survey_reply(self, action):
        survey = self.db.get('survey')
        if not survey or time.time()-survey['created'] > 600:
            return
        match = re.fullmatch('OV_' + survey['trip'] + '_(ov|auto|anders)', action)
        if not match:
            return
        actual = match[1]
        p = self.db['pending']
        done = self.ov_feedback(survey, actual)
        if p and p.get('trip') == survey['trip']:
            p['counted'] = True
            if actual == 'ov':
                self.db['pending'] = None
        self.save()
        if done:
            await self.notify('Vijf ov-ritten bevestigd. De extra controlevraag stopt. Parkeerwaarschuwingen blijven aan.')
        elif actual == 'auto':
            await self.notify('Correctie opgeslagen. Controleer de parkeervraag of start zo nodig zelf. Er is niets gestart.')

    async def vehicle(self, p):
        known = sorted({v for v in self.db['cars'].values() if v})
        labels = [('Kenteken invoeren', 'type'), ('Negeren', 'ignore')]
        if known:
            labels.insert(0, ('Bestaand kenteken', 'choose'))
        if not self.ui_url and self.http:
            self.ui_url = await app_url(self)
        if p.get('motion'):
            labels = [('Ander kenteken', 'type'), ('Niet parkeren', 'ignore')]
            if len(known) == 1:
                labels.insert(0, (known[0], 'plate:' + known[0]))
            elif known:
                labels.insert(0, ('Kies auto', 'choose'))
            if self.cfg.get('ov_herkenning', True) and not p.get('counted') and not p.get('selecting'):
                labels = [('Kies auto','select_car'), ('Niet parkeren','ignore'), ('Was ov-rit','ov')]
            await self.ask(p, f"Mogelijk geparkeerd in zone {p['code']}. Welke auto?", labels)
            return
        await self.ask(p, f"Welk kenteken hoort bij {p['name']}?", labels)

    async def choose(self, p, index=0):
        known = sorted({v for v in self.db['cars'].values() if v})
        options = [(v, 'plate:' + v) for v in known[index:index+2]]
        if len(known) > 2:
            options.append(('Volgende', 'next:' + str(index+2 if index+2 < len(known) else 0)))
        await self.ask(p, 'Kies het kenteken', options)

    async def eligible(self, p):
        if MOTION in self.rides or time.time()-p['created'] > 600:
            return False
        if self.aa_online:
            return False
        if p.get('via_aa'):
            aa = await self.api('/states/' + self.aa_sensor)
            if aa.get('state') != 'off':
                return False
        state = await self.api('/states/' + self.cfg['bluetooth_sensor'])
        current = devices(state)
        if current is None and p['mac'] == AA:
            return True
        if current is None or p['mac'] in current:
            return False
        # Een teruggekomen bestuurder kan zich alweer in een ander voertuig bevinden.
        return not any(self.db['cars'].get(m) for m in current)

    @phase('Garage controleren')
    async def garage_check(self, p):
        trace = p.pop('trace', None) or [p['fix']]
        try:
            verdict = await self.garages.lookup(self.http, trace)
            question = 'Sta je in de parkeergarage of op straat?'
        except Exception as e:
            self.diag.add('garagekaart_onbereikbaar')
            log.info('Garagekaart niet beschikbaar: %s', type(e).__name__)
            verdict = 'vraag'
            question = 'Garagekaart niet beschikbaar. Sta je in een garage of op straat?'
        self.diag.add(verdict)
        if verdict == 'straat':
            await self.zone(p)
        elif verdict == 'garage':
            self.db['pending'] = None
            self.save()
            self.last_result = 'Garage herkend · overgeslagen'
            await self.notify('Garage-inrit herkend. Straatparkeren overgeslagen.')
        else:
            await self.ask(p, question, [('Garage', 'garage'), ('Op straat', 'street')])

    async def garage_demo(self):
        if self.cfg['live']:
            return
        names = {'garage':'straatparkeren overslaan','straat':'straatparkeerzone opzoeken','vraag':'garage of straat vragen'}
        lines = [f'{name}: {names[classify(trace, data)]}' for name,trace,data in garage_examples()]
        await self.notify('Garageproef (gesimuleerd)\n' + '\n'.join(lines), tag='garageproef')

    @phase('Parkeerzone zoeken')
    async def zone(self, p):
        try:
            code = await resolve(self.http, p['fix'])
        except Exception as e:
            self.diag.add('zone_onzeker')
            log.info('Zonecheck: %s', type(e).__name__)
            await self.ask(p, 'Zone of betaaltijd onzeker. Vul de betaalcode van het bord in als hier nu betaald parkeren geldt.',
                           [('Zone invoeren', 'zone'), ('Overslaan', 'skip')])
            return
        await self.start(p, code)

    @phase('Parkeeractie starten')
    async def start(self, p, code, confirmed=False):
        if not confirmed and self.cfg['live'] and (
                not self.cfg.get('automatisch_starten', False) or p['mac'] == AA or p.get('manual_zone') or p.get('new_car')):
            number = p.get('plate') or self.db['cars'].get(p['mac'])
            if not number or self.db['active'] or not await self.eligible(p):
                self.db['pending'] = None
                self.save()
                await self.notify('Geen nieuwe sessie gestart. Controleer je parkeerstatus.')
                return
            p['code'] = str(code)
            self.diag.add('startvraag')
            labels = [('Start parkeren', 'confirm'), ('Niet parkeren', 'skip')]
            if self.cfg.get('ov_herkenning', True) and not p.get('counted'):
                labels.append(('Was ov-rit','ov'))
            await self.ask(p, f'Betaald parkeren starten voor {number} in zone {code}?', labels)
            return
        if self.db['active'] or not await self.eligible(p):
            self.db['pending'] = None
            self.save()
            await self.notify('Geen nieuwe sessie gestart. Controleer je parkeerstatus.')
            return
        # Kortstondige radio-onderbrekingen mogen geen parkeertransactie veroorzaken.
        delay = p['created'] + 20 - time.time()
        if delay > 0:
            await asyncio.sleep(delay)
        if not await self.eligible(p):
            self.db['pending'] = None
            self.save()
            return
        live = self.cfg['live']
        self.diag.add('startpoging')
        session = dict(mac=p['mac'], plate=p.get('plate') or self.db['cars'][p['mac']], zone=code, fix=p['fix'],
                       live=live, status='start_onzeker', started=time.time(), marker=None)
        self.db.update(active=session, pending=None)
        self.save()
        try:
            if live or self.cfg['gebruikersnaam']:
                result = await parking(self.cfg, 'start', session['plate'], code, live)
                if live:
                    session['marker'] = result
                elif result == 'gast':
                    session['guest_preview'] = True
            self.last_result = 'Parkeren gestart' if live else 'Proefstart'
            self.diag.add('start_ok')
            session['status'] = 'actief'
            self.save()
        except Exception as e:
            self.diag.add('start_onzeker')
            log.warning('Start niet bevestigd (%s)', type(e).__name__)
            if not live:
                self.db['active'] = None
                self.save()
            await self.notify('Start niet bevestigd. Controleer Mijn Stadsparkeren. Zie Herstel in de handleiding.')
            return
        status = 'Parkeren gestart' if live else 'Proefstart'
        if session.get('guest_preview'):
            status += ' als gast'
        if live and p.get('motion'):
            session['stop_action'] = 'PK_stop_' + secrets.token_hex(12)
            self.save()
            await self.notify(f"{status} · {session['plate']} · zone {code}. Stop zelf bij vertrek.",
                              [dict(title='Stop parkeren', action=session['stop_action'])], 'parkeerhulp-sessie')
            return
        await self.notify(status + f" · {session['plate']} · zone {code}")

    @phase('Parkeeractie stoppen')
    async def stop(self, s):
        self.diag.add('stoppoging')
        s['status'] = 'stop_onzeker'
        self.save()
        try:
            if s['live']:
                await parking(self.cfg, 'stop', s['plate'], s['zone'], True, s['marker'])
        except Exception as e:
            self.diag.add('stop_onzeker')
            log.warning('Stop niet bevestigd (%s)', type(e).__name__)
            await self.notify('Stop niet bevestigd. Controleer en beëindig zo nodig de sessie op de website.')
            return
        self.db['active'] = None
        self.save()
        self.last_result = 'Parkeren gestopt' if s['live'] else 'Proefstop'
        self.diag.add('stop_ok')
        await self.notify('Parkeren gestopt.' if s['live'] else 'Proefstop. De gesimuleerde sessie is afgerond.')

    async def reply(self, event):
        if event.get('action','').startswith('OV_'):
            await self.survey_reply(event['action'])
            return
        active = self.db['active']
        if (active and active.get('status') == 'actief' and active.get('stop_action')
                and event.get('action') == active['stop_action']):
            await self.stop(active)
            return
        choice = self.depart_choice
        if choice and event.get('action') in (choice, choice + '_no'):
            self.depart_choice = None
            active = self.db['active']
            if event['action'] == choice and active and self.aa_online:
                self.depart_plate = active['plate']
                if self.fix and abs(time.time()-self.fix['ts']) <= 90:
                    await self.check_departure(self.fix)
            return
        p = self.db['pending']
        if not p:
            return
        match = re.fullmatch('PK_' + p['id'] + r'_(\d+)', event.get('action',''))
        if not match or int(match[1]) >= len(p['choices']):
            return
        answer = p['choices'][int(match[1])][1]
        # Elke vraag heeft een eigen eenmalig antwoord, ook de vervolgkeuze.
        p['id'] = secrets.token_hex(8)
        text = str(event.get('reply_text','')).strip()
        if answer == 'select_car':
            p['selecting'] = True
            await self.vehicle(p)
            return
        if answer == 'ov':
            done = time.time()-p['created'] <= 600 and self.ov_feedback(p, 'ov')
            self.db['pending'] = None
            self.save()
            if done:
                await self.notify('Vijf ov-ritten bevestigd. De extra controlevraag stopt.')
            return
        if answer == 'confirm':
            if time.time()-p['created'] <= 600:
                self.ov_feedback(p, 'auto')
            self.diag.add('start_bevestigd')
            await self.start(p, p['code'], confirmed=True)
            return
        if answer == 'choose' or answer.startswith('next:'):
            await self.choose(p, int(answer.split(':')[1]) if ':' in answer else 0)
            return
        if answer == 'street':
            if await self.eligible(p):
                if p.get('motion'):
                    await self.vehicle(p)
                else:
                    await self.zone(p)
            else:
                self.db['pending'] = None
                self.save()
                await self.notify('Parkeervraag verlopen. Controleer je parkeerstatus.')
            return
        if answer in ('ignore', 'skip', 'garage'):
            if answer == 'ignore' and p['mac'] != AA:
                self.db['cars'][p['mac']] = None
            self.db['pending'] = None
            self.save()
            return
        if answer == 'zone':
            if not re.fullmatch(r'\d{1,10}', text):
                await self.ask(p, 'Voer de numerieke zonecode in.', [('Zone invoeren', 'zone'), ('Overslaan','skip')])
            else:
                p['manual_zone'] = True
                await self.start(p, text)
            return
        value = plate(answer[6:] if answer.startswith('plate:') else text)
        if not value:
            await self.vehicle(p)
            return
        if p['mac'] == AA:
            p['plate'] = value
        else:
            p['new_car'] = True
            self.db['cars'][p['mac']] = value
        self.save()
        confirmation = 'Kenteken ontvangen voor deze rit.' if p['mac'] == AA else 'Kenteken opgeslagen voor dit apparaat.'
        log.info(confirmation)
        try:
            await self.notify(confirmation, tag='parkeerhulp-kenteken')
        except Exception as error:
            log.warning('Kentekenbevestiging mislukt (%s)', type(error).__name__)
        if p.get('excluded') or not await self.eligible(p):
            self.db['pending'] = None
            self.save()
            await self.notify('Geen parkeeractie op deze plek of dit tijdstip.')
            return
        if p.get('motion'):
            await self.start(p, p['code'])
            return
        await self.garage_check(p)

    async def expire_motion(self, ride):
        async with self.event_lock:
            if self.rides.get(MOTION) is ride:
                self.rides.pop(MOTION)
                await self.dynamic.sync()

    async def activity(self, state):
        value = (state or {}).get('state')
        self.activity_status = 'Beschikbaar' if value and value != 'unavailable' else 'Onbeschikbaar'
        if value == 'in_vehicle':
            if MOTION in self.rides:
                self.rides[MOTION].pop('still', None)
            if self.db['pending'] and self.db['pending'].get('motion'):
                self.db['pending'] = None
                self.save()
            if (not self.aa_online and not self.rides and not self.db['active']
                    and not any(self.db['cars'].get(m) for m in self.bt or {})):
                self.diag.add('voertuig')
                await self.begin_ride(MOTION)
                ride = self.rides[MOTION]
                asyncio.get_running_loop().call_later(
                    4*3600, lambda: asyncio.create_task(self.expire_motion(ride)))
            return
        if MOTION in self.rides and value == 'still':
            ride = self.rides[MOTION]
            token = ride['still'] = secrets.token_hex(4)
            asyncio.get_running_loop().call_later(180, lambda: asyncio.create_task(
                self.expire_motion(ride)) if ride.get('still') == token else None)
        if MOTION not in self.rides or value == 'still':
            return
        ride = self.rides.pop(MOTION)
        trip = secrets.token_hex(8)
        guess = None
        try:
            if value not in ('walking', 'on_foot') or not ride['driven'] or self.db['active'] or self.aa_online:
                return
            if self.db['pending'] and time.time()-self.db['pending']['created'] <= 600:
                return
            if self.cfg.get('ov_herkenning', True):
                guess = prediction(ride, time.time())
                self.diag.add('voorspelling_' + guess)
            fix = await self.dynamic.arrival(ride['last'])
            if not fix or abs(time.time()-fix['ts']) > 90:
                self.diag.add('gps_ontbreekt')
                return
            if fix['place'].lower() in [z.lower() for z in self.cfg['uitzonderingen']]:
                self.diag.add('uitzondering')
                return
            try:
                code = await resolve(self.http, fix)
            except Exception:
                self.diag.add('zone_onzeker')
                return
            try:
                verdict = await self.garages.lookup(self.http, (ride['trace'] + [fix])[-60:])
            except Exception:
                verdict = 'vraag'
            if verdict == 'garage':
                self.diag.add('garage')
                return
            p = dict(id=secrets.token_hex(8), created=time.time(), mac=AA, motion=True, trip=trip, prediction=guess or 'onbekend', name='deze rit',
                     code=str(code), fix=fix, choices=[], excluded=False)
            self.db['pending'] = p
            self.diag.add('bewegingsvraag')
            if verdict != 'straat':
                await self.ask(p, 'Mogelijk geparkeerd. Sta je op straat?', [('Op straat','street'),('Nee','skip')])
            else:
                await self.vehicle(p)
        finally:
            await self.dynamic.sync()
            if guess == 'ov':
                await self.survey(trip)

    async def gps(self, state):
        fix = location(state)
        if not fix or abs(time.time()-fix['ts']) > 90:
            if self.rides and not self.gps_warning:
                self.gps_warning = True
                reason = 'ouder dan 90 seconden' if fix else 'onvolledig of onvoldoende nauwkeurig (maximaal 45 m)'
                await self.diagnose('gpsfout', 'Gps-meting overgeslagen · ' + reason + '.')
            return
        self.fix = fix
        if self.rides and all(r['first'] is None for r in self.rides.values()):
            await self.gps_received(fix)
        already_driving = any(r['driven'] for r in self.rides.values())
        for ride in self.rides.values():
            if ride['first'] is None:
                ride['first'] = fix
            if moved(ride['first'], fix, 250):
                ride['driven'] = True
            history = ride['trace']
            if history and fix['ts'] <= history[-1]['ts']:
                continue
            ride['trace'] = [v for v in history[-59:] if fix['ts']-v['ts'] <= 180] + [fix]
            ride['last'] = fix
        if not already_driving and any(r['driven'] for r in self.rides.values()):
            await self.diagnose('rit', 'Autorit herkend.')
        if self.cfg.get('ov_herkenning', True):
            self.transit.sample(self.http, self.rides.get(MOTION))
        await self.dynamic.sample(fix)
        await self.check_departure(fix)

    async def check_departure(self, fix):
        s = self.db['active']
        if not s or s['status'] != 'actief' or not moved(s['fix'], fix, 120):
            return
        same_bt = any(self.db['cars'].get(m) == s['plate'] or m == s['mac'] for m in self.bt or {})
        if same_bt or (self.aa_online and self.depart_plate == s['plate']):
            await self.stop(s)

    def new_ride(self):
        fresh = self.fix if self.fix and abs(time.time()-self.fix['ts']) <= 90 else None
        return dict(first=fresh, last=fresh, driven=False, trace=[fresh] if fresh else [])

    async def android_auto(self, state):
        value = (state or {}).get('state')
        if value == 'on' and not self.aa_online:
            self.aa_online = True
            self.rides.pop(MOTION, None)
            await self.begin_ride(AA)
            self.aa_known = {m for m in self.bt or {} if self.db['cars'].get(m)}
            if self.db['pending']:
                self.db['pending'] = None
                self.save()
            active = self.db['active']
            if active and active['status'] == 'actief' and not self.aa_known:
                self.depart_choice = 'PK_depart_' + secrets.token_hex(8)
                await self.notify(f"Rijd je weg met {active['plate']}? Na bevestiging stopt parkeren bij verplaatsing.",
                                  [dict(title='Ja, deze auto', action=self.depart_choice),
                                   dict(title='Andere auto', action=self.depart_choice+'_no')], 'parkeerhulp-vertrek')
            return
        if value == 'on' or not self.aa_online:
            return
        self.aa_online = False
        self.depart_choice = self.depart_plate = None
        ride = self.rides.pop(AA, None)
        if value != 'off' or not ride:
            await self.diagnose('reden', 'Android Auto-sensor uitgevallen. Aankomst onbekend.')
            return
        await self.disconnected('Android Auto', ride)
        if self.db['active']:
            await self.diagnose('reden', 'Er is al een parkeersessie. Geen nieuwe start.')
            return
        if not ride['driven']:
            return
        # Bij Bluetooth én projectie hoort de aankomst bij één rit.
        linked = self.aa_known
        if len(linked) == 1 and next(iter(linked)) in (self.bt or {}):
            await self.diagnose('wacht', 'Wachten tot de Bluetooth-verbinding met de auto verbreekt.')
            self.rides[next(iter(linked))] = ride
            return
        self.rides.clear()
        mac = next(iter(linked)) if len(linked) == 1 else AA
        await self.arrived(mac, 'deze Android Auto-rit', ride['last'], ride['trace'], via_aa=True)

    async def bluetooth(self, state):
        current = devices(state)
        before = self.bt or {}
        self.bt = current
        if current is None:
            if self.bt_available:
                await self.diagnose('sensor', 'Bluetooth-sensor of apparatenlijst ontbreekt. Bluetooth-ritdetectie onderbroken.')
            self.bt_available = False
            self.rides = {k:v for k,v in self.rides.items() if k in (AA, MOTION)}
            return
        self.bt_available = True
        if self.aa_online:
            self.aa_known.update(m for m in current if self.db['cars'].get(m))
        for mac in current.keys()-before.keys():
            if mac in self.db['cars'] and self.db['cars'][mac] is None:
                continue
            self.rides.pop(MOTION, None)
            if self.db['pending'] and self.db['pending'].get('motion'):
                self.db['pending'] = None
                self.save()
            await self.begin_ride(mac)
            if self.db['pending'] and self.db['pending']['mac'] == mac:
                self.db['pending'] = None
                self.save()
        arrivals = []
        for mac in before.keys()-current.keys():
            ride = self.rides.pop(mac, None)
            if ride:
                if self.aa_online:
                    await self.diagnose('los', 'Bluetooth losgekoppeld. Android Auto is nog actief.')
                else:
                    await self.disconnected('Bluetooth', ride)
            if ride and ride['driven']:
                arrivals.append((mac,ride['last'],ride['trace']))
        known = [r for r in arrivals if self.db['cars'].get(r[0])]
        arrivals = known or arrivals
        if self.aa_online or not arrivals:
            return
        if self.db['active']:
            await self.diagnose('reden', 'Er is al een parkeersessie. Geen nieuwe start.')
            return
        if any(self.db['cars'].get(m) for m in current):
            await self.diagnose('wacht', 'Een bekende auto is nog verbonden.')
            return
        if len(arrivals) != 1:
            await self.notify('Meerdere Bluetooth-apparaten tegelijk losgekoppeld. Controleer parkeren zelf.')
            return
        mac, fix, trace = arrivals[0]
        await self.arrived(mac, before[mac], fix, trace)

    @phase('Parkeerplek controleren')
    async def arrived(self, mac, name, fix, trace, via_aa=False):
        updated = await self.dynamic.arrival(fix)
        if updated is not fix:
            fix = updated
            trace = [point for point in trace if fix['ts'] - point['ts'] <= 180] + [fix]
        await self.dynamic.sync()
        if not fix or abs(time.time()-fix['ts']) > 90:
            self.diag.add('gps_ontbreekt')
            log.info('Geen recente parkeerlocatie bij aankomst.')
            await self.notify('Geen recente parkeerlocatie. Controleer parkeren zelf.')
            return
        excluded = fix['place'].lower() in [z.lower() for z in self.cfg['uitzonderingen']]
        if excluded:
            self.last_result = 'Uitzondering · overgeslagen'
            await self.diagnose('locatie', 'Locatie is een uitzondering. Parkeren overgeslagen.')
        if excluded and (mac == AA or mac in self.db['cars']):
            return
        if not excluded:
            await self.diagnose('locatie', 'Parkeerlocatie controleren.')
        p = dict(excluded=excluded, id=secrets.token_hex(8), created=time.time(), mac=mac, name=name, via_aa=via_aa, fix=fix, trace=trace, choices=[])
        self.db['pending'] = p
        self.save()
        if mac in self.db['cars']:
            await self.garage_check(p)
        else:
            await self.vehicle(p)

    async def connect(self):
        self.bt, self.fix, self.rides = None, None, {}
        self.dynamic.reset()
        self.dynamic.retry_after = 0
        self.aa_online = False
        self.depart_choice = self.depart_plate = None
        async with self.http.ws_connect('ws://supervisor/core/websocket', heartbeat=30) as ws:
            await ws.receive_json()
            await ws.send_json(dict(type='auth', access_token=os.environ['SUPERVISOR_TOKEN']))
            if (await ws.receive_json())['type'] != 'auth_ok':
                raise RuntimeError('Geen HA-toegang')
            for i, name in enumerate(('state_changed','mobile_app_notification_action','parkeerhulp_hersteld','parkeerhulp_portaalproef','parkeerhulp_auto_wijzigen','parkeerhulp_garageproef','parkeerhulp_ov_status','parkeerhulp_ov_reset'),1):
                await ws.send_json(dict(id=i,type='subscribe_events',event_type=name))
            self.connected = True
            self.diag.add('verbonden')
            log.info('Home Assistant verbonden. Proefmeldingen %s.', 'uit' if self.cfg['live'] else 'aan')
            # Oude ritten worden niet achteraf als nieuwe parkeeracties geboekt.
            await self.gps(await self.api('/states/'+self.cfg['tracker']))
            await self.bluetooth(await self.api('/states/'+self.cfg['bluetooth_sensor']))
            try:
                await self.android_auto(await self.api('/states/' + self.aa_sensor))
            except aiohttp.ClientResponseError as error:
                if error.status != 404:
                    raise
                log.info('Android Auto-sensor ontbreekt: %s. Bluetooth blijft actief.', self.aa_sensor)
            await self.dynamic.sync()
            try:
                status = await asyncio.wait_for(self.api('/states/' + self.activity_sensor), 4)
                self.activity_status = 'Beschikbaar' if status.get('state') != 'unavailable' else 'Onbeschikbaar'
                self.diag.add('activiteit_aanwezig' if status.get('state') != 'unavailable' else 'activiteit_onbeschikbaar')
            except Exception:
                self.activity_status = 'Onbeschikbaar'
                self.diag.add('activiteit_onbeschikbaar')
                log.info('Controleer de activiteitssensor %s. Bluetooth blijft actief.', self.activity_sensor)
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    break
                packet = msg.json()
                if packet.get('type') == 'result' and not packet['success']:
                    raise RuntimeError('Abonnement op HA-gebeurtenis mislukt')
                event = packet.get('event',{})
                data = event.get('data',{})
                kind = event.get('event_type')
                async with self.event_lock:
                    if kind == 'state_changed':
                        state = data.get('new_state')
                        if data['entity_id'] == self.activity_sensor:
                            await self.activity(state)
                        if data['entity_id'] == self.aa_sensor:
                            await self.android_auto(state)
                        if data['entity_id'] == self.cfg['tracker']:
                            await self.gps(state)
                        if data['entity_id'] == self.cfg['bluetooth_sensor']:
                            await self.bluetooth(state)
                        connection_changed = data['entity_id'] in (self.aa_sensor, self.cfg['bluetooth_sensor'])
                        retry_due = self.dynamic.retry_after and time.monotonic() >= self.dynamic.retry_after
                        if connection_changed or retry_due:
                            await self.dynamic.sync()
                    elif kind == 'mobile_app_notification_action':
                        await self.reply(data)
                    elif kind == 'parkeerhulp_auto_wijzigen' and event['context'].get('user_id'):
                        mac = str(data.get('adres', '')).upper()
                        value = plate(str(data.get('kenteken','')))
                        if mac in self.db['cars'] and not self.db['active'] and not self.db['pending']:
                            if data.get('vergeten') is True:
                                del self.db['cars'][mac]
                            elif value:
                                self.db['cars'][mac] = value
                            else:
                                continue
                            self.save()
                            await self.notify('Autokoppeling bijgewerkt.')
                    elif kind in ('parkeerhulp_ov_status','parkeerhulp_ov_reset') and event['context'].get('user_id'):
                        if kind == 'parkeerhulp_ov_reset' and data.get('bevestig') is True:
                            self.db.pop('survey', None)
                            self.db['ov_stats'] = {}
                            self.save()
                        stats = self.db.get('ov_stats', {})
                        lines = [f"Bevestigd ov: {stats.get('ov_ov',0)}/5"]
                        lines.extend(f'{k.replace("_"," → ")}: {v}' for k,v in sorted(stats.items()))
                        await self.notify('Ov-test · voorspelling → antwoord\n' + '\n'.join(lines))
                    elif kind == 'parkeerhulp_garageproef' and event['context'].get('user_id'):
                        await self.garage_demo()
                    elif kind == 'parkeerhulp_portaalproef' and event['context'].get('user_id'):
                        value, code = plate(str(data.get('kenteken',''))), str(data.get('zone',''))
                        if not value or not re.fullmatch(r'\d{1,10}', code):
                            await self.notify('Portaalproef: controleer het kenteken en de numerieke zonecode.')
                            continue
                        try:
                            preview = await parking(self.cfg, 'start', value, code, False)
                        except Exception as error:
                            reason = str(error) if isinstance(error, PortalError) else type(error).__name__
                            self.diag.add('portaalproef_fout')
                            log.warning('Portaalproef mislukt: %s', reason)
                            await self.notify(f'Portaalproef mislukt: {reason}. Er is niets gestart.')
                        else:
                            self.diag.add('portaalproef_ok')
                            log.info('Portaalproef gelukt. Geen parkeeractie gestart.')
                            result = 'Gastgegevens en zone gecontroleerd' if preview == 'gast' else 'Kenteken en zone geselecteerd'
                            await self.notify(f'Portaalproef gelukt. {result}. Er is niets gestart.')
                    elif kind == 'parkeerhulp_hersteld':
                        s = self.db['active']
                        if s and event['context'].get('user_id') and data.get('kenteken') == s['plate'] and data.get('sessie_gesloten') is True:
                            self.db['active'] = None
                            self.save()
                            await self.notify('Lokale sessie gewist na je controle.')


async def main():
    options = json.loads(Path('/data/options.json').read_text())
    if options['live'] and not all((options['gebruikersnaam'],options['wachtwoord'])):
        raise SystemExit('Vul de app-instellingen in en start opnieuw.')
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as http:
        app = App(http, options)
        runner = await start_ui(app)
        export = asyncio.create_task(app.diag.run())
        task = asyncio.current_task()
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
        try:
            await run(app)
        finally:
            export.cancel()
            await asyncio.gather(export, return_exceptions=True)
            await runner.cleanup()
            app.rides.clear()
            await app.dynamic.sync()


async def run(app):
    while True:
        try:
            s = app.db['active']
            if s and s['status'] != 'actief':
                await app.notify('Er is een onbevestigde sessie. Controleer het portaal en volg Herstel.')
            await app.connect()
        except Exception as e:
            app.diag.add('handshake_mislukt' if isinstance(e, aiohttp.WSServerHandshakeError) else 'verbinding_onderbroken')
            log.error('HA-verbinding of verwerking onderbroken: %s', type(e).__name__)
        finally:
            app.connected = False
        await asyncio.sleep(10)


if __name__ == '__main__':
    asyncio.run(main())
