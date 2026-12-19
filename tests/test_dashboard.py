import time
import unittest
import test_parking
from test_transit import ride_data
from dashboard import dashboard


class Dashboard(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_parking.Flow.asyncSetUp

    def test_motion(self):
        a=self.a
        self.assertIn('Verbinding verbroken',dashboard(a)[0])
        a.connected=True
        self.assertIn('Geen rit gedetecteerd',dashboard(a)[0])
        a.rides[self.mac]=dict(driven=False)
        self.assertIn('Wachten op gps',dashboard(a)[0])
        a.rides[self.mac]['driven']=True
        self.assertIn('Autorit actief',dashboard(a)[0])
        a.rides={'activity':dict(driven=True)}
        self.assertIn('type onbekend',dashboard(a)[0])
        a.rides['activity'].update(ride_data(time.time()))
        self.assertIn('Vermoedelijke ov-rit actief',dashboard(a)[0])

    def test_active(self):
        a=self.a
        a.connected=True
        a.db['active']=dict(plate='12AB34',zone='<test>',started=time.time()-123,live=True,status='actief')
        hero,fields=dashboard(a)
        self.assertIn('Geparkeerd',hero)
        self.assertNotIn('<test>',hero)
        self.assertIn('02 min',fields)
        a.db['active']['live']=False
        self.assertIn('Proefparkeren actief',dashboard(a)[0])
        a.db['active']['status']='stop_onzeker'
        self.assertIn('Stop niet bevestigd',dashboard(a)[0])
        a.db['active']['status']='start_onzeker'
        self.assertIn('Start niet bevestigd',dashboard(a)[0])

    def test_pending(self):
        self.a.connected=True
        for code,title in [('type','Kentekenvraag'),('zone','Zonecode'),('confirm','Parkeerstart'),('street','Garage')]:
            self.a.db['pending']=dict(choices=[('x',code)],mac=self.mac,created=time.time())
            self.assertIn(title,dashboard(self.a)[0])
