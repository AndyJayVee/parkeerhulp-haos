import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'parkeerhulp'))
from test_parking import Flow, bt

class AndroidAuto(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = Flow.asyncSetUp
    reply = Flow.reply

    async def gps(self, lat):
        await self.a.gps(dict(state='not_home',last_updated=datetime.now(timezone.utc).isoformat(),
                              attributes=dict(latitude=lat,longitude=5,gps_accuracy=5)))

    async def signal(self,value):
        self.aa = value
        await self.a.android_auto({'state':value})

    async def setup_usb(self):
        self.aa = 'off'
        self.bluetooth = bt()
        async def state(url):
            return {'state':self.aa} if url.endswith('_android_auto') else self.bluetooth
        self.a.api = AsyncMock(side_effect=state)
        await self.a.bluetooth(self.bluetooth)
        await self.gps(52)
        await self.signal('on')
        await self.gps(52.01)

    async def test_usb_unknown_and_departure(self):
        await self.setup_usb()
        await self.signal('off')
        self.assertIn('type',dict(self.a.db['pending']['choices']).values())
        await self.reply('type','12AB34')
        self.assertEqual(self.a.db['active']['plate'],'12AB34')
        self.assertNotIn('android_auto',self.a.db['cars'])
        await self.signal('on')
        token = self.a.depart_choice
        await self.gps(52.02)
        self.assertIsNotNone(self.a.db['active'])
        await self.a.reply({'action':token})
        self.assertIsNone(self.a.db['active'])
        await self.signal('off')
        await self.signal('on')
        await self.gps(52.03)
        await self.signal('off')
        self.assertEqual(self.a.db['pending']['mac'],'android_auto')
        self.assertIsNone(self.a.db['active'])

    async def test_loss_of_sensor_is_not_parking(self):
        await self.setup_usb()
        await self.signal('unavailable')
        await self.signal('off')
        self.assertIsNone(self.a.db['pending'])
        self.assertIsNone(self.a.db['active'])

    async def mixed(self, aa_first):
        await self.setup_usb()
        self.a.db['cars'][self.mac]='12AB34'
        self.bluetooth = bt(self.device)
        await self.a.bluetooth(self.bluetooth)
        if aa_first:
            await self.signal('off')
        self.bluetooth=bt()
        await self.a.bluetooth(self.bluetooth)
        if not aa_first:
            await self.signal('off')
        self.assertEqual(self.a.db['active']['mac'],self.mac)
        self.assertEqual(self.a.garages.lookup.await_count,1)

    async def test_usb_disconnect_first(self):
        await self.mixed(True)

    async def test_bluetooth_disconnect_first(self):
        await self.mixed(False)
