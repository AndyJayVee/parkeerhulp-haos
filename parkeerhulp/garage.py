"""Herken garage-inritten met lokale ritmetingen en OpenStreetMap-kaartgegevens."""
import math
import time
from functools import partial

# Alle afstanden na projectie zijn in meters rond de laatste gps-meting.
def xy(origin, p):
    return ((p['lon'] - origin['lon']) * 111320 * math.cos(math.radians(origin['lat'])),
            (p['lat'] - origin['lat']) * 111320)


def segment_distance(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = dx*dx + dy*dy
    t = max(0, min(1, ((p[0]-a[0])*dx + (p[1]-a[1])*dy)/length)) if length else 0
    return math.dist(p, (a[0]+t*dx, a[1]+t*dy))


def outline_distance(point, ring):
    return min(segment_distance(point,a,b) for a,b in zip(ring,ring[1:]))


def inside(p, ring):
    crossings = 0
    for a,b in zip(ring,ring[1:]):
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0] + (p[1]-a[1])*(b[0]-a[0])/(b[1]-a[1])
            crossings += x > p[0]
    return crossings % 2 == 1


def drove_inside(trace, project, door, ring):
    # Vereis een aaneengesloten reeks: buiten, bij de ingang, daarna twee
    # afzonderlijke nauwkeurige metingen binnen de bovengrondse contour.
    tail = []
    for fix in trace:
        if fix['acc'] > 12:
            tail = []
            continue
        if tail and not 0 < fix['ts'] - tail[-1]['ts'] <= 35:
            tail = []
        tail.append(fix)
    entered = False
    outside = False
    inward = []
    for fix in tail:
        p = project(fix)
        deep = outline_distance(p,ring) > fix['acc'] + 2
        if deep and not inside(p,ring):
            outside, entered, inward = True, False, []
        elif outside and math.dist(p,door) <= 10 + fix['acc']:
            entered, inward = True, []
        elif entered and deep and inside(p,ring):
            inward.append(fix)
        else:
            inward = []
    return len(inward) >= 2 and inward[-1]['ts'] - inward[0]['ts'] >= 3


def classify(trace, elements):
    last = trace[-1]
    project = partial(xy, last)
    near = 25 + last['acc']
    doors = []
    candidates = []
    uncertain = False
    for e in elements:
        tags = e.get('tags', {})
        if tags.get('amenity') == 'parking_entrance' and e['type'] == 'node':
            d = project(e)
            if math.dist((0,0),d) <= near:
                uncertain = True
            if tags.get('entrance') != 'exit' and tags.get('access') != 'no':
                doors.append(d)
            continue
        if e['type'] == 'node':
            uncertain |= math.dist((0,0),project(e)) <= near + 30
            continue
        if e['type'] == 'relation':
            # Ook bij een uit meerdere losse ways opgebouwde contour alleen vragen.
            bounds = e.get('bounds')
            if not bounds:
                uncertain = True
                continue
            lo = project({'lon':bounds['minlon'],'lat':bounds['minlat']})
            hi = project({'lon':bounds['maxlon'],'lat':bounds['maxlat']})
            uncertain |= lo[0]-near <= 0 <= hi[0]+near and lo[1]-near <= 0 <= hi[1]+near
            continue
        ring = list(map(project,e.get('geometry',[])))
        if len(ring) < 2:
            uncertain = True
            continue
        closed = len(ring)>=4 and ring[0] == ring[-1]
        within = closed and inside((0,0),ring)
        if within or outline_distance((0,0),ring) <= near:
            candidates.append((within, tags, ring))
    if len(candidates) == 1:
        within,tags,ring = candidates[0]
        if within and tags.get('parking') == 'multi-storey' and tags.get('location') != 'underground':
            if any(outline_distance(d,ring) <= 12 and drove_inside(trace, project, d, ring) for d in doors):
                return 'garage'
    return 'vraag' if candidates or uncertain else 'straat'


class GarageMap:
    def __init__(self):
        self.cache = {}

    async def lookup(self, http, trace):
        fix = trace[-1]
        cell = round(fix['lat'], 3), round(fix['lon'], 3)
        cached = self.cache.get(cell)
        if cached and time.monotonic() - cached[0] < 86400:
            return classify(trace,cached[1])
        area = f'(around:750,{cell[0]:.3f},{cell[1]:.3f})'
        query = ('[out:json][timeout:10];('
                 f'node["amenity"="parking_entrance"]{area};'
                 f'nwr["amenity"="parking"]["parking"~"^(underground|multi-storey)$"]{area};'
                 f'nwr["amenity"="parking"]["location"="underground"]{area};'
                 f'way["building"="parking"]{area};);out geom;')
        async with http.get('https://overpass-api.de/api/interpreter',params={'data':query},
                            headers={'User-Agent':'Parkeerhulp-HAOS/0.2'},timeout=16) as response:
            response.raise_for_status()
            payload = await response.json()
        if payload.get('remark') or not isinstance(payload.get('elements'),list):
            raise ValueError('Onvolledige garagekaart')
        elements = payload['elements']
        verdict = classify(trace,elements)
        if len(self.cache) >= 64:
            del self.cache[next(iter(self.cache))]
        self.cache[cell] = time.monotonic(),elements
        return verdict


def garage_examples():
    def point(x,y):
        return {'lat':52+y/111320,'lon':5+x/(111320*math.cos(math.radians(52)))}
    ring = [point(x,y) for x,y in [(0,-30),(80,-30),(80,30),(0,30),(0,-30)]]
    data = [dict(type='node', tags={'amenity':'parking_entrance'}, **point(0,0)),
            dict(type='way',tags={'amenity':'parking','parking':'multi-storey'},geometry=ring)]
    for name,positions in [('Inrijden',[(-40,0),(0,0),(20,0),(30,0)]),
                           ('Voorbijrijden',[(-35,-5),(-12,0),(-12,40),(-12,100)]),
                           ('Naast de inrit',[(-35,-5),(-12,0),(-12,2)])]:
        yield name,[dict(**point(x,y),ts=i*5,acc=4) for i,(x,y) in enumerate(positions)],data
