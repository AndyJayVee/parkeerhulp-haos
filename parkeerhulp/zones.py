import asyncio
import math
from datetime import datetime
from zoneinfo import ZoneInfo
from shapely import wkt
from shapely.geometry import Point
from shapely.affinity import scale, translate

DAYS = 'MAANDAG DINSDAG WOENSDAG DONDERDAG VRIJDAG ZATERDAG ZONDAG'.split()


class UnknownZone(Exception):
    pass


def quoted(value):
    return "'" + str(value).replace("'", "''") + "'"


async def rows(http, dataset, where):
    url = f'https://opendata.rdw.nl/resource/{dataset}.json'
    async with http.get(url, params={'$where': where, '$limit': '501'}) as response:
        response.raise_for_status()
        result = await response.json()
    if len(result) > 500:
        raise UnknownZone('Te veel resultaten')
    return result


def boundary(geometry, fix):
    poly = wkt.loads(geometry)
    if poly.geom_type not in ('Polygon', 'MultiPolygon') or not poly.is_valid:
        return 'unknown'
    local = scale(translate(poly, -fix['lon'], -fix['lat']),
                  111320 * math.cos(math.radians(fix['lat'])), 111320, origin=(0, 0))
    point = Point(0, 0)
    if local.boundary.distance(point) <= fix['acc'] + 4:
        return 'edge'
    return 'inside' if local.contains(point) else 'outside'


async def resolve(http, fix):
    now = datetime.now(ZoneInfo('Europe/Amsterdam'))
    day = now.strftime('%Y%m%d')
    stamp = now.strftime('%Y%m%d%H%M%S')
    iso = now.strftime('%Y-%m-%d')
    meters = await rows(http, 'cgqw-pfbp', f"within_circle(location,{fix['lat']},{fix['lon']},450) AND startdatesellingpoint <= '{iso}' AND (enddatesellingpoint IS NULL OR enddatesellingpoint > '{iso}')")
    ids = {m['sellingpointid'] for m in meters}
    if not ids:
        raise UnknownZone('Geen nabij verkooppunt')
    allowed = ','.join(str(int(i)) for i in ids)
    links = await rows(http, 'fk68-nf2y', f"sellingpointid in ({allowed}) AND startdatesellingpoint <= {day} AND (enddatesellingpoint IS NULL OR enddatesellingpoint > {day})")
    candidates = {}
    for row in links:
        candidates.setdefault((row['areamanagerid'], row['areaid']), set()).add(row['sellingpointid'])
    if len(candidates) > 20:
        raise UnknownZone('Te veel overlappende gebieden')
    async def inspect(key, codes):
        manager, area = key
        where = f"areamanagerid={int(manager)} AND areaid={quoted(area)}"
        regs = await rows(http, 'qtex-qwd8', where + f" AND usageid='BETAALDP' AND startdatearearegulation <= '{stamp}' AND (enddatearearegulation IS NULL OR enddatearearegulation > '{stamp}')")
        if not regs:
            return set()
        geometries = await rows(http, 'nsk3-v9n7', where + f" AND startdatearea <= '{iso}' AND (enddatearea IS NULL OR enddatearea > '{iso}')")
        states = {boundary(r['areageometryastext'], fix) for r in geometries}
        if not states or states & {'edge', 'unknown'}:
            raise UnknownZone('Onzekere gebiedsgrens')
        if 'inside' not in states:
            return set()
        times = await rows(http, 'ixf8-gtwq', f"areamanagerid={int(manager)} AND regulationid in ({','.join(quoted(r['regulationid']) for r in regs)}) AND startdatetimeframe <= '{stamp}' AND (enddatetimeframe IS NULL OR enddatetimeframe > '{stamp}')")
        hhmm = now.hour * 100 + now.minute
        if not times or any(t['daytimeframe'] not in DAYS for t in times):
            raise UnknownZone('Afwijkende of onbekende betaaltijden')
        current = [t for t in times if t['daytimeframe'] == DAYS[now.weekday()] and int(t['starttimetimeframe']) <= hhmm < int(t['endtimetimeframe'])]
        if not current or any(t.get('claimrightpossible') != 'J' or not t.get('farecalculationcode') for t in current):
            raise UnknownZone('Geen eenduidig actief parkeertijdvak')
        return codes
    matches = await asyncio.gather(*(inspect(k,v) for k,v in candidates.items()))
    codes = set().union(*matches)
    if len([m for m in matches if m]) != 1:
        raise UnknownZone('Geen uniek betaald parkeergebied')
    # Meerdere automaten kunnen exact hetzelfde tariefgebied bedienen.
    # Gebruik alleen verkooppunten met één geldige gebiedskoppeling.
    usable = [m for m in meters if m['sellingpointid'] in codes
              and sum(m['sellingpointid'] in values for values in candidates.values()) == 1]
    if not usable:
        raise UnknownZone('Geen uniek gekoppeld verkooppunt')
    def meter_distance(m):
        lon, lat = m['location']['coordinates']
        return math.hypot((lon-fix['lon'])*math.cos(math.radians(lat)), lat-fix['lat'])
    return min(usable, key=meter_distance)['sellingpointid']
