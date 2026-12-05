import math
import re
from datetime import datetime

MAC = re.compile(r'(?i)\b(?:[a-f0-9]{2}:){5}[a-f0-9]{2}\b')


def devices(state):
    if not state or state['state'] in ('unknown', 'unavailable'):
        return None
    entries = state['attributes'].get('connected_paired_devices')
    if not isinstance(entries, list):
        return None
    result = {}
    for entry in entries:
        match = MAC.search(str(entry))
        if match:
            name = MAC.sub('', str(entry)).strip(' ()-')
            result[match.group().upper()] = name or match.group().upper()
    return result


def location(state):
    if not state or state['state'] in ('unknown', 'unavailable'):
        return None
    a = state['attributes']
    try:
        lat, lon, acc = (float(a[key]) for key in ('latitude', 'longitude', 'gps_accuracy'))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 < acc <= 45):
            return None
        return dict(lat=lat, lon=lon, acc=acc, place=state['state'],
                    ts=datetime.fromisoformat(state['last_updated']).timestamp())
    except (ValueError, KeyError, TypeError):
        return None


def distance(a, b):
    dy = math.radians(a['lat'] - b['lat'])
    dx = math.radians(a['lon'] - b['lon'])
    h = math.sin(dy/2)**2 + math.cos(math.radians(a['lat'])) * math.cos(math.radians(b['lat'])) * math.sin(dx/2)**2
    return 12742000 * math.asin(min(1, math.sqrt(h)))


def moved(a, b, meters):
    return distance(a, b) > meters + a['acc'] + b['acc']


def plate(value):
    clean = value.upper().replace('-', '').replace(' ', '')
    return clean if re.fullmatch(r'[A-Z0-9]{6}', clean) and not clean.isalpha() and not clean.isdigit() else None
