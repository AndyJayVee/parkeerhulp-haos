"""Bedien alleen de zichtbare bediening van Mijn Stadsparkeren."""
import asyncio
import re
from contextlib import asynccontextmanager, contextmanager
from urllib.parse import urlparse
from playwright.async_api import async_playwright, TimeoutError as BrowserTimeout

HOST = 'mijn.stadsparkeren.nl'


def label(pattern):
    return re.compile(pattern, re.I)


async def unique(locator):
    visible = [x for x in await locator.all() if await x.is_visible()]
    if len(visible) != 1:
        raise ValueError('Portaal toont geen unieke bediening')
    return visible[0]


async def button(root, pattern):
    name = label(pattern)
    return await unique(root.get_by_role('button', name=name).or_(root.get_by_role('link', name=name)))


class PortalError(Exception):
    """Alleen vaste stapnamen en foutsoorten mogen naar logboek en telefoon."""


@contextmanager
def step(name):
    try:
        yield
    except (BrowserTimeout, TimeoutError):
        raise PortalError(f'{name} · wachttijd verstreken') from None
    except PortalError:
        raise
    except Exception as error:
        raise PortalError(f'{name} · {type(error).__name__}') from None


async def login(page, options):
    with step('Mijn Stadsparkeren openen'):
        response = await page.goto('https://' + HOST, wait_until='domcontentloaded', timeout=30000)
        if response and not response.ok:
            raise PortalError(f'Website openen · HTTP {response.status}')
    with step('Inlogformulier laden'):
        password = page.locator('input[type=password]:visible')
        await password.wait_for(timeout=30000)
        if urlparse(page.url).hostname != HOST:
            raise PortalError('Onbekend inlogdomein')
    with step('Inloggegevens invullen'):
        user = await unique(page.locator('input:is([type=email],[type=tel],[type=text],:not([type])):visible'))
        await user.fill(options['gebruikersnaam'])
        await password.fill(options['wachtwoord'])
    with step('Inloggen aanklikken'):
        await (await button(page, r'^(inloggen|log in|aanmelden)$')).click()
    with step('Inloggen · controleer je gegevens en eventuele extra verificatie'):
        await password.wait_for(state='hidden', timeout=20000)
    with step('Parkeeractie starten vinden na inloggen'):
        await page.get_by_text(label(r'^Parkeeractie starten$')).filter(visible=True).first.wait_for(timeout=25000)


@asynccontextmanager
async def dashboard(options):
    if not options.get('gebruikersnaam') or not options.get('wachtwoord'):
        raise PortalError('Vul gebruikersnaam en wachtwoord in bij Parkeerhulp')
    async with async_playwright() as pw:
        with step('Browser starten'):
            browser = await pw.chromium.launch(executable_path='/usr/bin/chromium', args=['--no-sandbox'])
        try:
            with step('Browservenster openen'):
                page = await browser.new_page(locale='nl-NL', timezone_id='Europe/Amsterdam')
                page.set_default_timeout(10000)
            await login(page, options)
            yield page
        finally:
            await browser.close()


def tokens(plate, zone):
    vehicle = label(r'(?<![A-Z0-9])' + r'[ -]?'.join(map(re.escape, plate)) + r'(?![A-Z0-9])')
    code = label(r'(?<!\d)' + re.escape(zone) + r'(?!\d)')
    return vehicle, code


async def session_row(page, plate, zone, *, required=True):
    vehicle, code = tokens(plate, zone)
    rows = page.locator('tr, [role=row], mat-card, .card').filter(has=page.get_by_text(label(r'^Stop\s*tijd$')))
    for attempt in range(25 if required else 1):
        matches = []
        for row in await rows.all():
            if await row.is_visible():
                text = await row.inner_text()
                if vehicle.search(text) and code.search(text):
                    matches.append(row)
        if len(matches) > 1:
            raise ValueError('Meerdere actieve sessies')
        if matches:
            return matches[0]
        if required:
            await asyncio.sleep(.2)
    if required:
        raise ValueError('Actieve sessie ontbreekt')
    return None


async def select_value(page, pattern, value, value_pattern):
    fields = page.get_by_label(label(pattern)).or_(page.get_by_placeholder(label(pattern))).filter(visible=True)
    await fields.first.wait_for()
    field = await unique(fields)
    if await field.evaluate("e => e.tagName === 'SELECT'"):
        options = [o for o in await field.locator('option').all() if value_pattern.search(await o.inner_text())]
        if len(options) != 1:
            raise ValueError('Geen unieke optie')
        await field.select_option(value=await options[0].get_attribute('value'))
    else:
        await field.click()
        if await field.is_editable() and await field.evaluate("e=> e.tagName === 'INPUT'"):
            await field.fill(value)
        result = page.get_by_role('option', name=value_pattern)
        await result.first.wait_for()
        await (await unique(result)).click()


async def parking(options, operation, plate, zone, mutate=False, marker=None):
    async with dashboard(options) as page:
        if operation == 'start':
            if await page.get_by_text(label(r'^Stop\s*tijd$')).count():
                raise PortalError('Er loopt al een sessie')
            with step('Parkeerformulier openen'):
                await (await button(page, r'^Parkeeractie starten$')).click()
            vehicle, code = tokens(plate, zone)
            with step('Parkeerzone selecteren'):
                await select_value(page, r'locatie|zone', zone, code)
            with step('Kenteken selecteren'):
                await select_value(page, r'kenteken', plate, vehicle)
            with step('Definitieve startknop controleren'):
                submit = await button(page, r'^Parkeeractie starten$')
            if not mutate:
                return None
            await submit.click()
            row = await session_row(page, plate, zone)
            # Een stabiel tijdstip maakt onderscheiding van een latere sessie mogelijk.
            clocks = re.findall(r'\b(?:[01]\d|2[0-3]):[0-5]\d\b', await row.inner_text())
            if not clocks:
                raise ValueError('Starttijd ontbreekt in actieve sessie')
            return clocks[0]
        row = await session_row(page, plate, zone)
        if not marker or marker not in await row.inner_text():
            raise ValueError('Actieve sessie komt niet overeen')
        await (await button(row, r'^Stop\s*tijd$')).click()
        dialog = await unique(page.locator('[role=dialog], .modal.show, mat-dialog-container'))
        await (await button(dialog, r'^(ja|bevestigen|stoppen|stop parkeeractie|bevestig)$')).click()
        await dialog.wait_for(state='hidden')
        await page.reload(wait_until='domcontentloaded')
        await page.get_by_text(label(r'^Parkeeractie starten$')).first.wait_for()
        if await session_row(page, plate, zone, required=False):
            raise ValueError('Sessie nog actief')
