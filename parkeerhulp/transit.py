"""Local comparison with national GTFS-RT snapshots. No phone data sent."""
import asyncio
import time
from google.transit.gtfs_realtime_pb2 import FeedMessage
from engine import distance

URL = 'https://gtfs.ovapi.nl/nl/vehiclePositions.pb'


def compare(data, trace, now):
    feed = FeedMessage.FromString(data)
    if not trace or abs(now - feed.header.timestamp) > 100:
        return None
    nearby = {}
    usable = False
    for entity in feed.entity:
        v = entity.vehicle
        if not (v.HasField('position') and v.timestamp and v.trip.trip_id):
            continue
        if abs(now - v.timestamp) > 100:
            continue
        fix = min(trace, key=lambda x: abs(x['ts'] - v.timestamp))
        if abs(fix['ts'] - v.timestamp) > 20:
            continue
        usable = True
        point = dict(lat=v.position.latitude, lon=v.position.longitude)
        if abs(point['lat'] - fix['lat']) < .002 and distance(fix, point) <= 65 + fix['acc']:
            nearby[v.trip.trip_id] = (v.timestamp, point)
    return nearby if usable else None


class Transit:
    def __init__(self):
        self.task = None
        self.next_fetch = 0

    def sample(self, http, ride):
        if http is None or not ride or not ride['driven'] or time.monotonic() < self.next_fetch:
            return
        if self.task and not self.task.done():
            return
        self.next_fetch = time.monotonic() + 55
        self.task = asyncio.create_task(self.fetch(http, ride))

    async def fetch(self, http, ride):
        try:
            async with asyncio.timeout(12):
                async with http.get(URL, allow_redirects=False) as response:
                    if response.status != 200:
                        return
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        data.extend(chunk)
                        if len(data) > 4_000_000:
                            return
                hits = await asyncio.to_thread(compare, bytes(data), list(ride['trace']), time.time())
                if hits is not None:
                    record(ride, hits, time.time())
        except Exception:
            # Missing data must never interrupt the parking flow.
            return


def record(ride, hits, now):
    snapshots = ride.setdefault('snapshots', [])
    snapshots[:] = [(t, h) for t, h in snapshots if now-t <= 900]
    snapshots.append((now, hits))


def prediction(ride, now):
    snapshots = [(t,h) for t,h in ride.get('snapshots', []) if 0 <= now-t <= 900]
    if len(snapshots) < 3 or now-snapshots[-1][0] > 180:
        return 'onbekend'
    trips = {}
    for _, hits in snapshots:
        for key, (stamp, point) in hits.items():
            trips.setdefault(key, {})[stamp] = point
    for points in trips.values():
        first, last = min(points), max(points)
        if len(points) >= 3 and last-first >= 90 and distance(points[first], points[last]) >= 400:
            return 'ov'
    return 'auto' if not trips else 'onbekend'
