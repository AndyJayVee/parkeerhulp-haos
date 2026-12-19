import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'parkeerhulp'))
from main import App
from engine import devices, plate
from zones import boundary


def bt(*names):
    return {'state':str(len(names)), 'attributes':{'connected_paired_devices':list(names)}}


def fix(lat):
    return dict(lat=lat,lon=5.,acc=5,place='not_home',ts=time.time())


class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.mac = 'AA:BB:CC:DD:EE:FF'
        self.device = self.mac+' (Tesla)'
        self.a = App(None, dict(live=False, gebruikersnaam='', mobile_device_id='phone', uitzonderingen=['home'],bluetooth_sensor='sensor.bt'), Path(self.temp.name)/'state.json')
        sleep = patch('main.asyncio.sleep', AsyncMock())
        sleep.start()
        self.addCleanup(sleep.stop)
        self.a.garages.lookup = AsyncMock(return_value='straat')
        self.a.notify = AsyncMock()
        self.a.api = AsyncMock(return_value=bt())
        self.resolver = patch('main.resolve',AsyncMock(return_value='12345'))
        self.resolver.start()
        self.addCleanup(self.resolver.stop)

    async def arrive(self):
        self.a.fix = fix(52)
        await self.a.bluetooth(bt(self.device))
        self.a.rides[self.mac].update(driven=True,last=fix(52.01))
        await self.a.bluetooth(bt())

    async def reply(self, selection, text='', device='phone'):
        p = self.a.db['pending']
        ix = [x[1] for x in p['choices']].index(selection)
        action = dict(action='PK_'+p['id']+'_'+str(ix),reply_text=text,device_id=device)
        await self.a.reply(action)
        return action

    async def test_first_trip_new_car_dry_run_and_replay(self):
        await self.arrive()
        await self.a.reply(dict(action='PK_verkeerd_0',reply_text='12AB34'))
        self.assertFalse(self.a.db['cars'])
        action = await self.reply('type','12-AB-34')
        await self.a.reply(action)
        self.assertEqual(self.a.db['active']['plate'],'12AB34')
        self.assertFalse(self.a.db['active']['live'])
        await self.a.bluetooth(bt(self.device))
        self.assertIsNotNone(self.a.db['active'])
        from datetime import datetime, timezone
        def gps(lat):
            return dict(state='not_home',last_updated=datetime.now(timezone.utc).isoformat(),attributes=dict(latitude=lat,longitude=5,gps_accuracy=5))
        await self.a.gps(gps(52.0101))
        self.assertIsNotNone(self.a.db['active'])
        await self.a.gps(gps(52.02))
        self.assertIsNone(self.a.db['active'])
        self.assertEqual(App(None,self.a.cfg,self.a.path).db['cars'][self.mac],'12AB34')

    async def test_unknown_zone_and_existing_plate(self):
        self.a.db['cars']['other'] = '12AB34'
        await self.arrive()
        await self.reply('choose')
        with patch('main.resolve',AsyncMock(side_effect=RuntimeError)):
            await self.reply('plate:12AB34')
        self.assertIsNone(self.a.db['active'])
        await self.reply('zone','33440')
        self.assertEqual(self.a.db['active']['zone'],'33440')

    async def test_ignore_persisted(self):
        await self.arrive()
        await self.reply('ignore')
        await self.a.bluetooth(bt(self.device))
        self.assertNotIn(self.mac,self.a.rides)

    async def test_reconnect_expiry_and_stale_reply(self):
        await self.arrive()
        self.a.db['pending']['created'] -= 700
        await self.reply('type','12AB34')
        self.assertIsNone(self.a.db['active'])

    async def test_unavailable_is_not_disconnect(self):
        await self.a.bluetooth(bt(self.device))
        self.a.rides[self.mac].update(driven=True,last=fix(52))
        await self.a.bluetooth(dict(state='unavailable',attributes={}))
        await self.a.bluetooth(bt())
        self.assertIsNone(self.a.db['pending'])

    async def test_uncertain_transaction_no_retry(self):
        self.a.db['cars'][self.mac]='12AB34'
        self.a.cfg['live']=True
        self.a.cfg['automatisch_starten'] = True
        with patch('main.parking',AsyncMock(side_effect=TimeoutError)) as submit:
            await self.arrive()
            await self.a.bluetooth(bt())
            self.assertEqual(submit.await_count,1)
        self.assertEqual(self.a.db['active']['status'],'start_onzeker')

    async def test_garage_blocks_live_portal(self):
        self.a.cfg['live'] = True
        self.a.garages.lookup.return_value = 'garage'
        await self.arrive()
        with patch('main.parking', AsyncMock()) as portal:
            await self.reply('type','12AB34')
            portal.assert_not_awaited()
        self.assertIsNone(self.a.db['active'])
        self.assertIsNone(self.a.db['pending'])

    async def test_ambiguous_live_only_starts_after_street_answer(self):
        self.a.cfg['live'] = True
        self.a.cfg['automatisch_starten'] = True
        self.a.db['cars'][self.mac] = '12AB34'
        self.a.garages.lookup.return_value = 'vraag'
        with patch('main.parking',AsyncMock(return_value='10:23')) as portal:
            await self.arrive()
            portal.assert_not_awaited()
            action = await self.reply('street')
            await self.a.reply(action)
            self.assertEqual(portal.await_count,1)
        self.assertTrue(self.a.db['active']['live'])

    async def test_map_unavailable_garage_choice(self):
        self.a.garages.lookup.side_effect = TimeoutError
        self.a.db['cars'][self.mac] = '12AB34'
        await self.arrive()
        await self.reply('garage')
        self.assertIsNone(self.a.db['active'])
        self.assertIsNone(self.a.db['pending'])

    def test_geography_and_mac(self):
        poly='POLYGON ((4.99 51.99, 5.01 51.99, 5.01 52.01, 4.99 52.01, 4.99 51.99))'
        self.assertEqual(boundary(poly,fix(52)),'inside')
        self.assertEqual(boundary(poly,fix(52.01)),'edge')
        self.assertEqual(boundary(poly,fix(52.02)),'outside')
        self.assertEqual(devices(bt(self.device)),{self.mac:'Tesla'})
        self.assertIsNone(plate('123456'))

if __name__ == '__main__':
    unittest.main()


class Ritdiagnose(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = Flow.asyncSetUp

    def messages(self):
        return [call.args[0] for call in self.a.notify.await_args_list]

    async def test_short_ride(self):
        await self.a.bluetooth(bt(self.device))
        await self.a.gps(None)
        await self.a.gps(None)
        await self.a.bluetooth(bt())
        self.assertEqual(sum('Gps-meting overgeslagen' in m for m in self.messages()), 1)
        self.assertIn('te weinig recente gps', self.messages()[-1])
        self.assertIsNone(self.a.db['pending'])

    async def test_live_silent(self):
        self.a.cfg['live'] = True
        await self.a.bluetooth(bt(self.device))
        await self.a.bluetooth(bt())
        self.a.notify.assert_not_awaited()

    async def test_notification_failure_preserves_ride(self):
        self.a.notify.side_effect = TimeoutError()
        await self.a.bluetooth(bt(self.device))
        self.assertIn(self.mac, self.a.rides)

    async def test_ride_sequence(self):
        from datetime import datetime, timezone
        self.a.fix = fix(52)
        await self.a.bluetooth(bt(self.device))
        for lat in (52.01, 52.02):
            await self.a.gps(dict(state='not_home', last_updated=datetime.now(timezone.utc).isoformat(),
                                  attributes=dict(latitude=lat, longitude=5, gps_accuracy=5)))
        await self.a.bluetooth(bt())
        self.assertEqual([call.kwargs['tag'] for call in self.a.notify.await_args_list[:-1]],
                         ['rit-verbinding', 'rit-gps', 'rit-rit', 'rit-los', 'rit-locatie'])
        self.assertIsNotNone(self.a.db['pending'])
