import asyncio
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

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

    async def start_slow(self):
        await self.a.bluetooth(test_parking.bt(self.device))
        self.a.rides[self.mac]['driven'] = True
        self.a.dynamic.previous = dict(test_parking.fix(52), ts=0)
        await self.a.dynamic.sample(dict(test_parking.fix(52), ts=30))
        self.assertEqual(self.a.dynamic.interval, 5)

    async def test_timeout_without_updates_and_rearm_after_motion(self):
        with patch('dynamic_gps.delay', new_callable=AsyncMock) as wait:
            await self.start_slow()
            await self.a.dynamic.fast_task
            wait.assert_awaited_once_with(120)
        gps = self.a.dynamic
        self.assertEqual(gps.interval, 30)
        await gps.sample(dict(test_parking.fix(52), ts=60))
        self.assertEqual(gps.interval, 30)
        await gps.sample(dict(test_parking.fix(52.004), ts=90))
        await gps.sample(dict(test_parking.fix(52.004), ts=120))
        self.assertEqual(gps.interval, 5)
        gps.reset()

    async def test_disconnect_cancels_timer(self):
        await self.start_slow()
        timer = self.a.dynamic.fast_task
        self.a.rides.clear()
        await self.a.dynamic.sync()
        with self.assertRaises(asyncio.CancelledError):
            await timer
        self.assertEqual(self.commands()[-1]['data']['command'], 'turn_off')

    async def test_failed_reset_retries_without_location(self):
        await self.start_slow()
        self.a.api.side_effect = [TimeoutError(), None]
        with patch('dynamic_gps.delay', new_callable=AsyncMock) as wait:
            wait.side_effect = [None, None]
            with patch('dynamic_gps.time', monotonic=unittest.mock.Mock(side_effect=[0, 0, 0, 31])):
                await self.a.dynamic.fast_task
        self.assertEqual(self.a.dynamic.interval, 30)
