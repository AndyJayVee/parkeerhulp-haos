import unittest
from unittest.mock import patch, AsyncMock
import test_parking as flow
from test_parking import fix, bt


class Motion(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = flow.Flow.asyncSetUp
    arrive = flow.Flow.arrive
    reply = flow.Flow.reply

    async def walk(self):
        self.a.cfg.update(live=True, automatisch_starten=True)
        self.a.fix = fix(52)
        await self.a.activity(dict(state='in_vehicle'))
        self.a.rides['activity'].update(driven=True,last=fix(52.01))
        await self.a.activity(dict(state='walking'))

    async def test_default_and_replay(self):
        self.a.cfg['live'] = True
        self.a.db['cars'][self.mac] = '12AB34'
        with patch('main.parking',AsyncMock(return_value='12:34')) as portal:
            await self.arrive()
            portal.assert_not_awaited()
            p = self.a.db['pending']
            ident = p['id']
            await self.a.remind(p, ident, 'test', [])
            self.assertIn('Herinnering',self.a.notify.await_args.args[0])
            event = await self.reply('confirm')
            await self.a.reply(event)
            self.assertEqual(portal.await_count,1)
            self.a.notify.reset_mock()
            await self.a.remind(p, ident, 'test', [])
            self.a.notify.assert_not_awaited()

    async def test_no_car_never_automatic(self):
        with patch('main.parking',AsyncMock(return_value='12:34')) as portal:
            await self.walk()
            await self.reply('select_car')
            await self.reply('type','12AB34')
            self.assertFalse(self.a.db['cars'])
            portal.assert_not_awaited()
            await self.reply('confirm')
            session = self.a.db['active']
            self.assertEqual(session['plate'],'12AB34')
            await self.a.reply(dict(action=session['stop_action']))
            self.assertIsNone(self.a.db['active'])
            self.assertEqual(portal.await_count,2)

    async def test_ambiguous_garage(self):
        self.a.garages.lookup.return_value = 'vraag'
        await self.walk()
        await self.reply('street')
        await self.reply('ignore')
        self.assertIsNone(self.a.db['pending'])
        self.assertFalse(self.a.db['cars'])

    async def test_unknown_zone(self):
        with patch('main.resolve',AsyncMock(side_effect=RuntimeError)):
            await self.walk()
        self.assertIsNone(self.a.db['pending'])

    async def test_reconnect(self):
        await self.walk()
        await self.a.bluetooth(bt(self.device))
        self.assertIsNone(self.a.db['pending'])

    async def test_bluetooth_wins(self):
        await self.a.activity(dict(state='in_vehicle'))
        await self.a.bluetooth(bt(self.device))
        await self.a.activity(dict(state='walking'))
        self.assertEqual(list(self.a.rides),[self.mac])
        self.assertIsNone(self.a.db['pending'])

    async def test_no_automatic_first_registration(self):
        self.a.cfg.update(live=True, automatisch_starten=True)
        with patch('main.parking',AsyncMock()) as portal:
            await self.arrive()
            await self.reply('type','12AB34')
            portal.assert_not_awaited()
            await self.reply('skip')
            self.assertIsNone(self.a.db['active'])

    async def test_alarm(self):
        from main import App
        self.a.cfg['notify_service'] = 'test'
        await App.notify(self.a,'Test',[dict(action='test',title='Test')],'parkeerhulp-vraag')
        data = self.a.api.await_args.args[1]['data']
        self.assertEqual(data['channel'],'alarm_stream')
        self.assertEqual(data['priority'],'high')
