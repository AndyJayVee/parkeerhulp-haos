import time
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import test_parking
from dynamic_gps import DynamicGPS


class DynamicTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await test_parking.Flow.asyncSetUp(self)
        self.a.cfg.update(dynamische_gps=True, tracker='device_tracker.phone', notify_service='mobile_app_phone')
        self.a.dynamic = DynamicGPS(self.a)

    def commands(self):
        return [call.args[1] for call in self.a.api.await_args_list if len(call.args) == 2]

    async def test_unknown_bluetooth_speed_and_disconnect(self):
        await self.a.bluetooth(test_parking.bt(self.device))
        self.assertEqual(self.commands()[0]['data']['high_accuracy_update_interval'], 30)
        self.assertEqual(self.commands()[1]['data']['command'], 'turn_on')
        now = time.time()
        for age, lat in [(70, 52), (40, 52.006), (10, 52.0061), (5, 52.007)]:
            await self.a.gps(dict(state='not_home', last_updated=datetime.fromtimestamp(now-age, timezone.utc).isoformat(),
                                  attributes=dict(latitude=lat, longitude=5, gps_accuracy=5)))
        self.assertEqual([p['data']['high_accuracy_update_interval'] for p in self.commands()
                          if 'high_accuracy_update_interval' in p['data']], [30, 5, 30])
        await self.a.bluetooth(test_parking.bt())
        self.assertEqual(self.commands()[-2]['message'], 'request_location_update')
        self.assertEqual(self.commands()[-1]['data']['command'], 'turn_off')
        self.assertEqual(self.a.db['pending']['mac'], self.mac)

    async def test_projection_keeps_gps(self):
        await self.a.android_auto({'state':'on'})
        await self.a.bluetooth(test_parking.bt(self.device))
        await self.a.bluetooth(test_parking.bt())
        await self.a.dynamic.sync()
        self.assertEqual(len(self.commands()), 2)
        await self.a.android_auto({'state':'off'})
        await self.a.dynamic.sync()
        self.assertEqual(self.commands()[-1]['data']['command'], 'turn_off')

    async def test_ignored_device(self):
        self.a.db['cars'][self.mac] = None
        await self.a.bluetooth(test_parking.bt(self.device))
        await self.a.dynamic.sync()
        self.assertFalse(self.commands())

    async def test_recover_after_disable(self):
        self.a.db['gps_owned'] = True
        self.a.dynamic.enabled = False
        await self.a.dynamic.sync()
        self.assertEqual(self.commands()[0]['data']['command'], 'turn_off')
        self.assertNotIn('gps_owned', self.a.db)

    async def test_arrival_refresh(self):
        async def service(route, *args):
            if route.startswith('/states/'):
                return dict(state='home',last_updated=datetime.now(timezone.utc).isoformat(),
                            attributes=dict(latitude=52.1,longitude=5,gps_accuracy=8))
        self.a.api = AsyncMock(side_effect=service)
        result = await self.a.dynamic.arrival(test_parking.fix(52))
        self.assertEqual(result['place'], 'home')

    async def test_failed_command_preserves_ride(self):
        self.a.api.side_effect = TimeoutError()
        await self.a.bluetooth(test_parking.bt(self.device))
        self.assertIn(self.mac, self.a.rides)
        self.assertIsNone(self.a.dynamic.interval)
