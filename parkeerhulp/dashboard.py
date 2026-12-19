"""Read-only view of the local state. No network or parking operations."""
from functools import wraps
from html import escape
import time
from transit import prediction


def phase(label):
    def decorate(fn):
        @wraps(fn)
        async def run(app, *args, **kwargs):
            previous = app.phase
            app.phase = label
            try:
                return await fn(app, *args, **kwargs)
            finally:
                app.phase = previous
        return run
    return decorate


def ride_state(app, now):
    if not app.connected:
        return 'Ritstatus onbekend', 'Geen verbinding'
    source = ('Android Auto' if app.aa_online else 'Bewegingssensor' if 'activity' in app.rides
              else 'Bluetooth' if app.rides else 'Geen')
    if not app.rides:
        return 'Geen rit gedetecteerd', source
    if not any(r['driven'] for r in app.rides.values()):
        return 'Wachten op verplaatsing', source
    if 'activity' in app.rides:
        r = app.rides['activity']
        guess = prediction(r, now) if app.cfg.get('ov_herkenning', True) else 'onbekend'
        return {'ov':'Vermoedelijke ov-rit actief', 'auto':'Vermoedelijke autorit actief',
                'onbekend':'Rit actief · type onbekend'}[guess], source
    return 'Autorit actief', source


def dashboard(app):
    now = time.time()
    s, p = app.db.get('active'), app.db.get('pending')
    mode = 'Live' if app.cfg['live'] else 'Proef'
    ride, source = ride_state(app, now)
    title, detail, tone = ride, source, 'blue'
    if not app.rides:
        detail = 'Parkeerhulp wacht op een rit.'
    rows = []
    if s:
        info = f"{s['plate']} · zone {s['zone']}"
        mode = 'Live' if s['live'] else 'Proef'
        if s['status'] == 'actief':
            title = 'Geparkeerd' if s['live'] else 'Proefparkeren actief'
            tone = 'green'
            detail = info
            minutes = max(0, int((now-s['started'])/60))
            rows.append(('Parkeerduur', f'{minutes//60} u {minutes%60:02} min'))
            if s.get('stop_action'):
                rows.append(('Vertrek', 'Stop via de melding'))
        elif app.phase and app.connected:
            title, detail = app.phase, info
        else:
            title = 'Start niet bevestigd' if s['status']=='start_onzeker' else 'Stop niet bevestigd'
            detail, tone = info + ' · Controleer Mijn Stadsparkeren.', 'red'
    elif app.phase:
        title, detail = app.phase, 'Even geduld. Er is nog geen start bevestigd.'
    elif p and p.get('choices'):
        choices = {v for _,v in p['choices']}
        title = ('Kentekenvraag actief' if 'type' in choices else
                 'Parkeerstart bevestigen' if 'confirm' in choices else
                 'Garage of straat?' if 'street' in choices else
                 'Zonecode gevraagd' if 'zone' in choices else 'Auto kiezen')
        detail, tone = 'Antwoord via de melding op je telefoon.', 'amber'
        if 'type' in choices:
            detail = 'Vul hieronder je kenteken in.'
        if 'confirm' in choices:
            detail = f"{p.get('plate') or app.db['cars'].get(p['mac'], '')} · zone {p.get('code','')} · Bevestig via de melding."
        if now-p["created"] > 600 and "type" not in choices:
            title, detail = 'Parkeervraag verlopen', 'Controleer zelf of je moet betalen.'
        if p.get('excluded'):
            detail = 'Uitgezonderde locatie. Alleen het kenteken vastleggen.'
    elif app.rides and not any(r['driven'] for r in app.rides.values()) and (
            not app.fix or abs(now-app.fix['ts'])>90):
        title = 'Wachten op gps'
    if not app.connected:
        if not s:
            title, detail = 'Verbinding verbroken', 'Parkeerhulp probeert opnieuw te verbinden.'
        else:
            detail += ' · Verbinding verbroken. Controleer het portaal.'
        tone = 'red'
    if ride != title:
        rows.append(('Rit',ride))
    rows.append(('Ritbron',source))
    if app.fix:
        age = max(0,int(now-app.fix['ts']))
        gps = f"± {app.fix['acc']:.0f} m · " + (f'{age} s geleden' if age <= 90 else 'verouderd')
    else:
        gps = 'Geen recente meting'
    rows.extend([('Gps',gps),('Bluetooth-sensor','Beschikbaar' if app.bt_available and app.connected and app.bt is not None else 'Geen gegevens'),
                 ('Activiteitssensor',app.activity_status if app.connected else 'Onbekend'),
                 ('Starten','Simulatie' if not app.cfg['live'] else 'Automatisch waar mogelijk' if app.cfg.get('automatisch_starten') else 'Na bevestiging')])
    if app.depart_choice:
        rows.append(('Vertrek','Bevestig de auto via de melding'))
    stats = app.db.get('ov_stats',{})
    if app.cfg.get('ov_herkenning',True):
        count = stats.get('ov_ov',0)
        rows.append(('Ov-controle','Afgerond' if count>=5 else f'{count} van 5 bevestigd'))
        if now-app.db.get('survey',{}).get('created',0)<=600:
            rows.append(('Ov-vraag','Open op je telefoon'))
        if stats:
            rows.extend([('Auto bleek ov',str(stats.get('auto_ov',0))),('Ov bleek auto',str(stats.get('ov_auto',0)))])
    if app.last_result:
        rows.append(('Laatste actie',app.last_result))
    fields = ''.join(f'<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>' for k,v in rows)
    connection = 'Verbonden' if app.connected else 'Offline'
    return (f'<section class="{tone}"><small>{mode} · {connection}</small>'
            f'<h1>{escape(title)}</h1><p>{escape(detail)}</p></section>', f'<dl>{fields}</dl>')
