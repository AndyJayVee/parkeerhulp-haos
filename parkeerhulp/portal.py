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


def start_controls(page):
    # Material Icons kan een pictogramnaam aan de toegankelijke naam toevoegen.
    name = label(r'^(?:(?:add|add_circle|local_parking|parking|p|play_arrow|\+)\s*)?parkeer\s*actie\s+starten\s*(?:chevron_right|arrow_forward|\+)?$')
    controls = page.get_by_role('button', name=name).or_(page.get_by_role('link', name=name))
    caption = page.get_by_text(label(r'^parkeer\s*actie\s+starten$'))
    return controls.or_(page.locator('button, a, [role=button]').filter(has=caption)).filter(visible=True)


async def dashboard_ready(page, timeout=25000):
    controls = start_controls(page)
    stop = page.get_by_text(label(r'^Stop\s*tijd$')).filter(visible=True)
    try:
        await controls.or_(stop).or_(dashboard_tile(page)).first.wait_for(timeout=timeout)
    except BrowserTimeout:
        if await page.locator('input[type=password]:visible').count():
            raise PortalError('Inlogscherm opnieuw zichtbaar. Controleer je aanmelding') from None
        if await page.locator('input[autocomplete=one-time-code]:visible').count() or await page.get_by_text(
                label(r'verificatiecode|bevestigingscode|tweestapsverificatie')).filter(visible=True).count():
            raise PortalError('Extra verificatie zichtbaar. Controleer Mijn Stadsparkeren') from None
        if await page.get_by_role('dialog').count():
            raise PortalError('Dialoogvenster zichtbaar. Controleer Mijn Stadsparkeren') from None
        if await page.get_by_text(label(r'^Dashboard$')).filter(visible=True).count():
            raise PortalError('Dashboard zichtbaar, startknop ontbreekt. Controleer je parkeeropties') from None
        raise PortalError('Na inloggen geen herkenbaar dashboard. Controleer het scherm in Mijn Stadsparkeren') from None


def zone_fields(page):
    pattern = label(r'locatie|zone')
    return page.get_by_label(pattern).or_(page.get_by_placeholder(pattern)).filter(visible=True)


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
        await dashboard_ready(page)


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


def dashboard_tile(page):
    # De starttegel op de welkomstpagina kan een klikbaar div-element zijn.
    return page.get_by_text(label(r'^\s*parkeeractie\s+starten\s*(?:→|arrow_forward|arrow_right_alt)?\s*$')).filter(visible=True)


def guest_name(options):
    name = (options.get('gastnaam') or '').strip()
    if not name:
        raise PortalError('Kenteken ontbreekt. Vul gastnaam in bij Parkeerhulp om als gast te parkeren')
    return name


async def guest_field(page, caption):
    title = label(r'^\s*' + caption + r'\s*[:*]?\s*$')
    fields = page.get_by_label(title).or_(page.get_by_placeholder(title))
    # Sommige formulieren tonen een los opschrift naast het invoerveld.
    row = page.get_by_text(title).locator('xpath=ancestor::*[.//input or .//textarea][1]')
    row = row.locator('xpath=self::*[count(.//input[not(@type="hidden")] | .//textarea)=1]')
    if not await fields.filter(visible=True).count():
        fields = row.locator('input, textarea')
    fields = fields.and_(page.locator(
        'input:not([type=hidden]):not([disabled]):not([readonly]), textarea:not([disabled])'
    )).filter(visible=True)
    await fields.first.wait_for()
    return await unique(fields)


async def fill_guest(page, options, plate):
    values = [('Naam', guest_name(options)), ('Kenteken', plate), ('Beschrijving', 'Parkeerhulp')]
    fields = []
    for caption, value in values:
        with step('Gast aanmelden · ' + caption):
            field = await guest_field(page, caption)
            await field.click()
            await field.fill(value)
            await field.blur()
            fields.append((field, value, caption))
    return fields


async def verify_guest(fields):
    for field, value, caption in fields:
        actual = (await field.input_value()).strip()
        if caption == 'Kenteken':
            actual = actual.upper().replace('-', '').replace(' ', '')
        if actual != value:
            raise PortalError('Gastgegevens controleren · ' + caption)


async def select_value(page, pattern, value, value_pattern, options=None):
    zone = pattern == 'locatie|zone'
    fields = page.get_by_label(label(pattern)).or_(page.get_by_placeholder(label(pattern)))
    if not zone:
        fields = fields.or_(page.get_by_text(label(r'^Kenteken selecteren$')))
    fields = fields.filter(visible=True)
    await fields.first.wait_for()
    field = fields.first
    if await field.evaluate("e => e.tagName === 'SELECT'"):
        field = await unique(fields)
        choices = await field.locator('option').all()
        matches = [o for o in choices if value_pattern.search(await o.inner_text())]
        if not zone and not matches:
            guests = [o for o in choices if (await o.inner_text()).strip().lower() == 'gast aanmelden']
            if len(guests) == 1:
                guest_name(options)
                await field.select_option(index=await guests[0].evaluate('o => o.index'))
                return None
        if len(matches) != 1:
            raise PortalError('Geen unieke optie voor ' + ('zone' if zone else 'kenteken'))
        await field.select_option(index=await matches[0].evaluate('o => o.index'))
        return field, True

    if zone:
        field = await unique(fields)
    await field.click()
    if await field.evaluate("e => e.tagName === 'INPUT'") and await field.is_editable():
        await field.fill(value)

    # De eerste code van een rij is bepalend. Een nummer in de omschrijving telt niet.
    prefix = label(r'^\s*' + value_pattern.pattern + r'(?=\s|,|$)')
    rows = page.locator('[role=option], li, .dropdown-item, [role=menuitem], mat-option').filter(has_text=prefix)
    badges = page.get_by_text(label(r'^\s*' + value_pattern.pattern + r'\s*$'))
    candidates = rows.or_(badges).filter(visible=True)
    try:
        await candidates.first.wait_for()
    except BrowserTimeout:
        if zone or await candidates.count():
            raise
        guest = page.get_by_text(label(r'^\s*(?:GAST\s*)?Gast aanmelden\s*$')).filter(visible=True)
        if await guest.count() != 1:
            raise PortalError('Kenteken ontbreekt en geen unieke gastoptie zichtbaar') from None
        guest_name(options)
        await guest.click()
        return None
    if await rows.filter(visible=True).count():
        target = await unique(rows)
    else:
        # Een rij kan dezelfde code tweemaal tonen, als badge en als omschrijving.
        matches = []
        for badge in await badges.filter(visible=True).all():
            if await badge.evaluate("""e => {
                const parent = e.parentElement;
                if (e.closest('button[type=submit],h1,h2,h3')) return false;
                return !parent || !Array.from(parent.children).some(c =>
                    c === e ? false : c.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING &&
                    c.innerText?.trim());
            }"""):
                matches.append(badge)
        if len(matches) != 1:
            raise PortalError('Geen eenduidige keuze in de lijst voor ' + ('zone' if zone else 'kenteken'))
        target = matches[0]
    await target.click()
    return field, False


async def verify_selection(page, selected, pattern, name):
    field, native = selected
    if native:
        text = await field.locator('option:checked').inner_text()
    elif name == 'zone':
        text = await field.evaluate("e => e.value || e.placeholder || e.innerText || ''")
    else:
        chosen = page.get_by_text(label(r'^\s*' + pattern.pattern + r'\s*$')).filter(visible=True)
        if await page.get_by_text(label(r'^Kenteken selecteren$')).filter(visible=True).count():
            raise PortalError('Kenteken is nog niet geselecteerd')
        if await chosen.count() == 1:
            return
        text = await field.evaluate("e => e.value || e.innerText || ''", timeout=1500)
    if not pattern.match(text.strip()):
        raise PortalError('Controle van gekozen ' + name + ' mislukt')


async def check_submit(submit):
    await submit.click(trial=True)
    active = await submit.evaluate("""button => {
        if (button.matches(':disabled,[aria-disabled=true],.disabled')) return false;
        const style = getComputedStyle(button);
        const rgb = style.backgroundColor.match(/[0-9.]+/g)?.map(Number);
        if (!rgb || rgb[3] === 0 || style.pointerEvents === 'none') return false;
        const [r,g,b] = rgb;
        return b > 110 && b > r + 45 && b > g + 35;
    }""")
    return active


async def parking(options, operation, plate, zone, mutate=False, marker=None):
    async with dashboard(options) as page:
        if operation == 'start':
            if not await zone_fields(page).count() and await page.get_by_text(label(r'^Stop\s*tijd$')).filter(visible=True).count():
                raise PortalError('Er loopt al een sessie')
            with step('Parkeerformulier openen'):
                if not await zone_fields(page).count():
                    controls = start_controls(page)
                    if not await controls.count():
                        await page.get_by_text(label(r'^Welkom bij Stadsparkeren')).first.wait_for()
                        controls = dashboard_tile(page)
                    opener = await unique(controls)
                    if await opener.evaluate("e => !!e.closest('form, [role=dialog], mat-dialog-container')"):
                        raise PortalError('Startknop in formulier of dialoog. Controleer de parkeerpagina')
                    await opener.click()
            vehicle, code = tokens(plate, zone)
            with step('Parkeerzone selecteren'):
                selected_zone = await select_value(page, r'locatie|zone', zone, code)
            with step('Kenteken selecteren'):
                selected_plate = await select_value(page, r'kenteken', plate, vehicle, options)
            guest_fields = None
            if selected_plate is None:
                guest_fields = await fill_guest(page, options, plate)
            with step('Definitieve startknop controleren'):
                controls = start_controls(page)
                await controls.first.wait_for()
                submit = await unique(controls)
                for _ in range(20):
                    if await check_submit(submit):
                        break
                    await asyncio.sleep(.15)
                else:
                    raise PortalError('Bevestigingsknop is niet blauw en actief')
                await verify_selection(page, selected_zone, code, 'zone')
                if guest_fields:
                    await verify_guest(guest_fields)
                else:
                    await verify_selection(page, selected_plate, vehicle, 'kenteken')
            if not mutate:
                return 'gast' if guest_fields else None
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
        await dashboard_ready(page)
        if await session_row(page, plate, zone, required=False):
            raise ValueError('Sessie nog actief')
