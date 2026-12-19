import time
import unittest
from unittest.mock import patch, AsyncMock
import test_parking as flow
from transit import prediction, compare, FeedMessage, record


def ride_data(now):
    ride = {}
    for i in range(3):
        t = now - (2-i)*60
        record(ride, {'same': (t,dict(lat=52+i*.004,lon=5))}, t)
    return ride


class TransitTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = flow.Flow.asyncSetUp
    reply = flow.Flow.reply
    arrive = flow.Flow.arrive

    def test_feed_and_staleness(self):
        f = FeedMessage()
        f.header.gtfs_realtime_version='1.0'
        f.header.timestamp=1000
        v=f.entity.add(id='vehicle').vehicle
        v.timestamp=998
        v.trip.trip_id='trip'
        v.position.latitude=52
        v.position.longitude=5
        fix=flow.fix(52)
        fix['ts']=1000
        self.assertIn('trip',compare(f.SerializeToString(),[fix],1000))
        self.assertIsNone(compare(f.SerializeToString(),[fix],1200))
        fix['lat']=53
        self.assertEqual(compare(f.SerializeToString(),[fix],1000),{})

    def test_trace(self):
        r=ride_data(1000)
        self.assertEqual(prediction(r,1000),'ov')
        self.assertEqual(prediction(r,1400),'onbekend')
        r['snapshots'][1][1].clear()
        self.assertEqual(prediction(r,1000),'onbekend')
        for t,h in r['snapshots']:
            h.clear()
        self.assertEqual(prediction(r,1000),'auto')

    async def predicted(self):
        self.a.cfg['live']=True
        self.a.rides['activity']=dict(ride_data(time.time()),driven=True,last=flow.fix(52),trace=[])
        await self.a.activity(dict(state='walking'))
        return 'OV_'+self.a.db['pending']['trip']+'_'

    async def test_five_and_replay(self):
        for i in range(5):
            token=await self.predicted()
            for _ in range(2):
                await self.a.reply(dict(action=token+'ov'))
            self.assertIsNone(self.a.db['pending'])
        self.assertEqual(self.a.db['ov_stats'],{'ov_ov':5})
        await self.predicted()
        self.assertNotIn('survey',self.a.db)
        self.assertTrue(self.a.db['pending'])
        await self.reply('ignore')
        self.assertEqual(self.a.db['ov_stats'],{'ov_ov':5})

    async def test_false_ov_keeps_parking(self):
        token=await self.predicted()
        await self.a.reply(dict(action=token+'auto'))
        await self.reply('select_car')
        await self.reply('type','12AB34')
        with patch('main.parking',AsyncMock(return_value='12:30')) as portal:
            await self.reply('confirm')
            portal.assert_awaited_once()
        self.assertEqual(self.a.db['ov_stats'],{'ov_auto':1})

    async def test_false_car(self):
        self.a.cfg['live']=True
        self.a.db['cars'][self.mac]='12AB34'
        await self.arrive()
        await self.reply('ov')
        self.assertEqual(self.a.db['ov_stats'],{'auto_ov':1})
        self.assertIsNone(self.a.db['active'])
        self.assertEqual(self.a.db['cars'][self.mac],'12AB34')

    async def test_skip(self):
        self.a.cfg['live']=True
        self.a.db['cars'][self.mac]='12AB34'
        await self.arrive()
        await self.reply('skip')
        self.assertNotIn('ov_stats',self.a.db)
