"""Kentekeninvoer achter Home Assistant Ingress."""
import logging
import re
from html import escape
from pathlib import Path

from aiohttp import web
from engine import plate
from dashboard import dashboard

log = logging.getLogger('parkeren')
template = Path(__file__).with_name('registration.html').read_text()


def registration_pending(pending):
    return pending and any(value == 'type' for _, value in pending['choices'])


def page(content, status=200):
    return web.Response(text=template.replace('<!--content-->', content), content_type='text/html',
                        status=status, headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})


def form(pending, error=''):
    temporary = pending['mac'] == 'android_auto'
    hint = ('Dit kenteken geldt alleen voor deze rit.' if temporary else
            'Parkeerhulp onthoudt het kenteken voor dit Bluetooth-apparaat.')
    ignore = 'Deze rit overslaan' if temporary else 'Dit apparaat negeren'
    return f"""
    <h1>Welk kenteken hoort hierbij?</h1>
    <p class="device">{escape(pending['name'])}</p>
    <form method="post">
      <input type="hidden" name="question" value="{escape(pending['id'])}">
      <label for="plate">Kenteken</label>
      <input id="plate" name="plate" placeholder="12-AB-34" maxlength="12"
             required autocapitalize="characters" autocomplete="off" spellcheck="false">
      <p role="alert">{error}</p>
      <p>{hint}</p>
      <button name="choice" value="type">Opslaan</button>
      <button class="secondary" name="choice" value="ignore" formnovalidate>{ignore}</button>
    </form>"""


def screen(app, error='', message=''):
    hero, fields = dashboard(app)
    pending = app.db['pending']
    entry = form(pending, error) if registration_pending(pending) else ''
    return page(f'<div id="hero" aria-live="polite">{hero}</div><div id="result">{escape(message)}</div>'
                f'<div id="entry">{entry}</div><div id="fields">{fields}</div>'
                '<footer id="updated">Status geladen</footer>')


def make_webapp(app):
    async def handle(request):
        if request.remote != '172.30.32.2':
            raise web.HTTPForbidden()
        if request.method == 'GET':
            return screen(app)
        data = await request.post()
        async with app.event_lock:
            pending = app.db['pending']
            if not registration_pending(pending) or data.get('question') != pending['id']:
                return page('<h1>Deze vraag is verlopen</h1><p>Open de nieuwste melding.</p>', 409)
            choice = data.get('choice', 'type')
            if choice not in ('type', 'ignore'):
                raise web.HTTPBadRequest()
            value = plate(data.get('plate', ''))
            if choice == 'type' and not value:
                return screen(app, 'Gebruik zes letters en cijfers samen, bijvoorbeeld 12-AB-34.')
            index = next(i for i, (_, kind) in enumerate(pending['choices']) if kind == choice)
            temporary = pending['mac'] == 'android_auto'
            await app.reply(dict(action=f"PK_{pending['id']}_{index}", reply_text=value or ''))
            if choice == 'ignore':
                result = 'Rit overgeslagen' if temporary else 'Apparaat genegeerd'
            else:
                result = 'Kenteken voor deze rit ontvangen' if temporary else 'Kenteken opgeslagen'
            return screen(app, message=result)

    site = web.Application(client_max_size=4096)
    site.router.add_get('/', handle, allow_head=False)
    site.router.add_post('/', handle)
    return site


async def start_ui(app):
    runner = web.AppRunner(make_webapp(app), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, '0.0.0.0', 8099).start()
    return runner


async def app_url(app):
    try:
        async with app.http.get('http://supervisor/addons/self/info', headers=app.auth,
                                timeout=5) as response:
            response.raise_for_status()
            slug = (await response.json())['data']['slug']
            if re.fullmatch(r'[a-zA-Z0-9_-]+', slug):
                return '/app/' + slug
    except Exception as error:
        log.warning('App-link niet beschikbaar (%s)', type(error).__name__)
    return None
