# Parkeerhulp voor Home Assistant OS

Deze lokale app voor een amd64-mini-pc luistert naar de Home Assistant Companion App op één Android-telefoon. De browser draait in de lokale app. Begin in proefmodus. Het portaalgedeelte is getest met een nagebouwde browserpagina. De echte schermen achter de login en de werking op jouw telefoon vereisen een praktijktest.

## Actuele status

Kies Webinterface openen bij Parkeerhulp. Het scherm ververst elke drie seconden zolang het zichtbaar is. De bovenste kaart toont de parkeersessie, open vraag of rit. De ritbron, gps, sensoren en ov-controle staan eronder. Een kenteken kun je direct invullen, andere vragen beantwoord je via de telefoonmelding.

Geparkeerd betekent dat Parkeerhulp een bevestigde start heeft opgeslagen. De app controleert het portaal niet doorlopend. Controleer bij een storing, handmatige wijziging of onbevestigde actie zelf Mijn Stadsparkeren. Een ov-rit blijft een inschatting.

## Ov-ritten controleren (0.9.0)

**ov_herkenning** staat standaard aan. Controleer of Detected activity en dynamische gps aanstaan. Tijdens een herkende bewegingsrit zonder Bluetooth-rit of Android Auto haalt de app bij gps-updates maximaal eenmaal per 55 seconden de landelijke voertuigposities op via https://gtfs.ovapi.nl/nl/vehiclePositions.pb. De vergelijking gebeurt lokaal. De telefoonlocatie wordt niet naar OVapi gestuurd. Dit kost netwerkverkeer op de HA-machine. De dekking verschilt per vervoerder.

Een ov-vermoeden vereist ten minste drie verschillende tijdstippen bij dezelfde ov-rit, minimaal 90 seconden en 400 meter uit elkaar. Bij te weinig, verouderde of twijfelachtige gegevens blijft de uitkomst onbekend. Drie bruikbare controles zonder overeenkomst geven een autovermoeden. Bluetooth- en Android Auto-ritten gelden bij een startvraag als autovermoeden. De voorspelling onderdrukt geen parkeerwaarschuwingen.

Bij vermoedelijk ov krijg je naast eventuele parkeervragen een aparte melding. Kies Ja, ov om de bijbehorende open parkeervraag te sluiten. Nee, auto laat de parkeervraag beschikbaar. Anders registreert een aparte categorie. De controle start of stopt nooit zelf een betaalde sessie. Na vijf correct bevestigde ov-ritten stopt de extra controle. De meting past de herkenningsregels niet automatisch aan.

Bij de startvraag of de eerste autokeuze zonder verbinding kun je Was ov-rit kiezen. Dit annuleert de open vraag en registreert de correctie. Alleen een expliciete startbevestiging telt als auto. Per rit geldt het eerste expliciete antwoord binnen tien minuten. Niet parkeren en een verlopen vraag tellen op zichzelf niet mee. De app bewaart de telling lokaal over herstarts heen. Het privélog vermeldt voorspellingen en antwoorden als vaste codes.

Voer in Hulpmiddelen bij Gebeurtenissen **parkeerhulp_ov_status** uit zonder gegevens om je telling op je telefoon te ontvangen. Om de telling en leerfase opnieuw te beginnen gebruik je **parkeerhulp_ov_reset** met `bevestig: true`. Dit wist geen eerdere logregels.

## Eerst live testen met bevestiging

Vanaf 0.8.0 staat **automatisch_starten** standaard uit, ook bij een update. Laat **live** uit voor simulaties. Met **live** aan vraagt Parkeerhulp na de zonecontrole om een keuze tussen Start parkeren en Niet parkeren. Controleer het kenteken en de code op het parkeerbord. Zonder antwoord volgt geen start. Na 60 seconden volgt één herinnering per open parkeervraag. De vraag verloopt tien minuten na aankomst. Controleer of de actie daadwerkelijk loopt in Mijn Stadsparkeren.

Zet **automatisch_starten** alleen aan als je na je tests bekende auto's zonder startvraag wilt laten parkeren. Een nieuw of tijdelijk kenteken en een handmatig ingevoerde zone vragen ook dan bevestiging. Een onzekere garage vraagt eerst of je op straat staat. De bestaande vertrekcontrole voor gekoppelde auto's blijft actief.

## Zonder Bluetooth of Android Auto

Activeer in de Android Companion-app bij Sensoren beheren de activiteitssensor (Detected activity), geef toestemming voor fysieke activiteit en zet dynamische_gps aan. De app leidt de entiteitsnaam af uit bluetooth_sensor. Vul bij activiteit_sensor de exacte sensor-entiteit in als deze afwijkt. Na herstart vermeldt het privélog activiteit_aanwezig of activiteit_onbeschikbaar.

Een overgang naar in_vehicle zonder andere rit start de gps-controle. Na voldoende verplaatsing en walking of on_foot controleert Parkeerhulp de plek. Bij een herkende garage, uitzondering of onzekere betaalzone volgt geen startvraag via dit vangnet. Bij twijfel over een garage volgt een extra vraag. Een busrit kan ook als voertuig tellen. Alleen stilstaan is onvoldoende. Na drie minuten still of vier uur vervalt deze detectie. Een rit die al bezig was bij het opstarten kan worden gemist.

Kies je auto en bevestig apart. Het kenteken geldt alleen voor deze rit. Gebruik Stop parkeren in de sessiemelding bij vertrek en controleer de eindtijd in het portaal. Als de melding weg is, stop dan zelf in Mijn Stadsparkeren en volg zo nodig Herstel. Android bepaalt het volume en de weergave van alarm_stream. Controleer het alarmvolume en de pop-upinstellingen op je telefoon.
## Installatie

1. Voeg deze repository toe aan de Home Assistant-appwinkel via de installatielink op de projectpagina. Gebruik op je Samsung je bestaande Tailscale-verbinding.
2. Open **Parkeerhulp** in de appwinkel en klik op **Installeren**. De eerste build downloadt Chromium en Python-pakketten.
3. Open in de Android Companion App **Instellingen → Companion-app → Sensoren beheren**. Activeer **Bluetooth-verbinding**, achtergrondlocatie en de locatie-tracker. Geef de gevraagde Bluetooth- en locatietoestemmingen en gebruik nauwkeurige locatie. Home Assistant moet ook via mobiel internet bereikbaar zijn voor je telefoon. Voor de proefrit heb je regelmatige locatie-updates nodig. Gebruik zo nodig de modus voor hoge nauwkeurigheid tijdens het rijden.
4. Zoek via **Ontwikkelaarstools → Toestanden** de Bluetooth-sensor en de device tracker van jouw Samsung. Controleer tijdens een Bluetooth-verbinding of het attribuut **connected_paired_devices** adresgegevens heeft. Controleer bij de tracker **latitude**, **longitude** en **gps_accuracy**. Zoek onder **Ontwikkelaarstools → Acties** de meldingsactie voor je telefoon.
5. Vul in de configuratie **bluetooth_sensor**, **tracker** en **notify_service** in. Voor de meldingsactie vul je het gedeelte na **notify.** in. Laat **live** uit. Onder **uitzonderingen** staan de trackerstatussen voor privéplekken, standaard **home**. Voeg bijvoorbeeld de status van je eigen werkterrein toe. Sla op en start de app.

## Eerst proberen

Laat gebruikersnaam en wachtwoord leeg voor een gesimuleerde rit. Verbind de Samsung met het handsfree-/audioapparaat van de auto. Rijd enkele straten, parkeer en laat de verbinding verbreken. Na minstens 250 meter aantoonbare verplaatsing verschijnt voor een nieuw apparaat de vraag om een Nederlands kenteken. Kies een bestaand kenteken, typ een kenteken of negeer dit apparaat permanent. De app herkent een apparaat aan zijn Bluetooth-adres. Een autoradio die zijn adres wisselt kan opnieuw de vraag oproepen. Ook een headset kan de eerste keer worden aangeboden. De Companion-sensor vermeldt het soort apparaat niet altijd.

Een antwoord op een oude melding mag de auto nog koppelen. Een parkeeropdracht vervalt na tien minuten of zodra je opnieuw verbindt. Op een uitgezonderde locatie vraagt de app zo nodig naar het kenteken en slaat het parkeren over. Een proefstart en proefstop maken geen boeking. Voor een stop moeten dezelfde auto en telefoon weer verbonden zijn en moet de telefoon minstens 120 meter plus de meetonnauwkeurigheid zijn verplaatst.

## De site testen zonder te boeken

Gebruik een Stadsparkeren-account met e-mailadres, wachtwoord en een geregistreerd kenteken of vul voor een leenauto de gastnaam in. Vul je inloggegevens in de app-configuratie in en herstart. Laat **live** uit.

Open in Home Assistant **Ontwikkelaarstools → Gebeurtenissen**. Stuur de gebeurtenis **parkeerhulp_portaalproef** met deze gegevens, aangepast naar je eigen kenteken en een bekende betaalzone:

```yaml
kenteken: 12AB34
zone: '12345'
```

De browser probeert in te loggen en het kenteken en de zone te selecteren. Hij sluit voordat hij de definitieve startknop indrukt. Bekijk de melding op je telefoon. Als de echte website aanvullende verificatie vraagt, andere bediening toont of een sessie heeft lopen, kan deze controle mislukken. Bij een mislukte proef eerst de bediening met je account controleren. De app omzeilt geen extra inlogverificatie.

Zet **live** pas aan wanneer je daadwerkelijk een betaalde straatparkeersessie wilt uitvoeren. Herstart na het wijzigen van de configuratie. Controleer bij de eerste echte parkeeractie op de website of de juiste sessie is gestart en bij vertrek is afgesloten. Een eenmaal live gestarte sessie blijft ook na overschakelen naar proefmodus als live sessie geregistreerd.

## Hoe de zone wordt gekozen

De app bewaart de laatste nauwkeurige positiemeting tijdens de verbinding en accepteert die tot 90 seconden oud. Bluetooth-verlies bepaalt het einde van de rit. Er is een wachttijd van twintig seconden met een nieuwe verbindingscontrole voordat een sessie wordt aangevraagd. De trigger blijft een benadering van parkeren. Een locatie op privéterrein binnen een betaalzone kan dezelfde coördinaten opleveren als de straat ernaast. Leg zulke vaste plekken vast onder uitzonderingen.

De zonezoeker gebruikt vijf openbare RDW-tabellen. Nabije verkooppunten, hun gebiedskoppelingen, WGS84-gebiedsgrenzen, betaalregelingen en weekdag/tijdvakken leveren samen een kandidaat. De locatie én nauwkeurigheid moeten binnen de contour passen. Verkooppunten binnen 450 meter begrenzen de zoekactie. Verschillende automaten mogen hetzelfde gebied bedienen. Dan kiest de app het dichtstbijzijnde eenduidig gekoppelde verkooppunt. De website moet de code accepteren. Bij meerdere mogelijke gebieden, afwijkende regels, onvoldoende gegevens of een netwerkfout vraagt de app je de code op het bord te controleren. Er is geen garantie op dekking in iedere straat. Buiten een herkenbaar actief tijdvak kun je de vraag overslaan. Vakantiedagen en lokaal afwijkende tarieven zijn niet zelfstandig volledig gemodelleerd. Een sessie die aanvankelijk buiten een betaald tijdvak valt wordt later niet vanzelf gestart als het tarief ingaat.

Telkens als een boeking onzeker is, kijk je in het portaal. Als er geen telefoonmeldingen komen, controleer de verbinding, Companion-sensoren en het logboek. Het systeem kan een rit missen tijdens uitval van HA, internet of locatiemeting. Tijdens een herstart zonder bekende rit wordt geen oude aankomst achteraf geboekt.

## Herstel bij een onzekere boeking

De app bewaart een voorgenomen live actie vóór het bedienen van de website. Na een onduidelijke bevestiging volgt geen tweede betaalopdracht. Controleer Mijn Stadsparkeren, beëindig zo nodig de echte sessie en controleer of ze gesloten is. Stuur dan in **Ontwikkelaarstools → Gebeurtenissen** de gebeurtenis **parkeerhulp_hersteld** met:

```yaml
kenteken: 12AB34
sessie_gesloten: true
```

Vul je eigen kenteken in, in hoofdletters zonder streepjes. Dit wist alleen de lokale sessiestatus. De koppelingen tussen auto en kenteken blijven bewaard in de privégegevens van de app. Je Home Assistant-back-up kan de inloggegevens en autokoppelingen bevatten.

## Een kenteken wijzigen of een genegeerde auto herstellen

Gebruik de HA-gebeurtenis **parkeerhulp_auto_wijzigen** als er geen lokale sessie of open keuze is. Geef **adres** op met het Bluetooth-adres uit de Companion-sensor en **kenteken** met het nieuwe kenteken. Om de koppeling te vergeten geef je in plaats van kenteken **vergeten: true** op. Bij de volgende herkende rit vraagt de app opnieuw naar het kenteken.

## Bronnen

- [Stadsparkeren, rondleiding door het webportaal](https://stadsparkeren.nl/rondleiding-door-mijn-stadsparkeren)
- [RDW-gebiedsgeometrie](https://opendata.rdw.nl/d/nsk3-v9n7), [geoverkooppunten](https://opendata.rdw.nl/d/cgqw-pfbp), [verkooppunten](https://opendata.rdw.nl/d/fk68-nf2y), [gebiedsregelingen](https://opendata.rdw.nl/d/qtex-qwd8), [tijdvakken](https://opendata.rdw.nl/d/ixf8-gtwq)
- [Home Assistant Companion, Android-sensoren](https://companion.home-assistant.io/docs/core/sensors/) en [meldingsacties](https://companion.home-assistant.io/docs/notifications/actionable-notifications/)

## Garageherkenning (v0.2.0)

Zowel in live- als proefmodus vergelijkt de app de laatste drie minuten van de rit met garagecontouren en auto-inritten op © [OpenStreetMap-bijdragers](https://www.openstreetmap.org/copyright). De route wordt lokaal beoordeeld. De openbare Overpass-dienst ontvangt bij een nieuwe kaartopvraag het afgeronde zoekcentrum (drie decimalen); de app hergebruikt de kaart maximaal een dag. Thuis en andere ingestelde uitzonderingen blijven voorrang houden.

Bij een duidelijke rit door een gemarkeerde ingang naar de binnenkant van een bovengrondse parkeergarage slaat de app straatparkeren over. Bij een ondergrondse garage, een onduidelijke eindpositie nabij een inrit of een mislukte kaartopvraag vraagt de telefoon **Garage** of **Op straat**. Kies Garage om over te slaan. Op straat hervat de controle van zone en betaaltijd. Dit werkt voor garages die op de kaart staan. Als de gps-meting al bij aankomst te oud is, blijft de bestaande melding om zelf te controleren gelden.

### Drie scenario’s thuis testen

Laat **live uit**. Ga naar **Instellingen → Hulpmiddelen → Gebeurtenissen** en verstuur **parkeerhulp_garageproef** met lege gebeurtenisgegevens. Je krijgt één melding met de uitkomst van drie gesimuleerde routes: inrijden, voorbijrijden en naast de inrit stoppen. Er worden geen ritten, openstaande keuzes of parkeersessies gewijzigd. Daarna kun je in proefmodus met je eigen auto testen.

## Android Auto (v0.3.0)

Zet op de Android-telefoon in de Companion-app onder Sensoren beheren de sensor Android Auto aan. Zoek onder Instellingen → Hulpmiddelen → Statussen naar android_auto. De schakelaar moet tijdens projectie aan staan en na verbreken uit. Vul de binary_sensor-entiteit in bij android_auto_sensor als de automatisch afgeleide naam afwijkt. Een leeg veld probeert binary_sensor.<telefoonnaam>_android_auto op basis van de ingestelde Bluetooth-sensor. Ontbreekt die entiteit, dan blijft Bluetooth zelfstandig werken.

Dezelfde rit- en gps-drempels gelden bij USB en draadloze projectie. De eerste proef begint wanneer je opnieuw verbindt. Bij één bekende Bluetooth-auto gebruikt de app het gekoppelde kenteken. Zonder bekende auto vraagt de app na de rit om een kenteken voor deze rit. Een volgend Android Auto-contact zonder herkenbare auto kan van een ander voertuig komen. Bij een open sessie krijg je daarom bij verbinden een kentekenvraag voor vertrek. Na bevestiging én voldoende verplaatsing volgt de stop. Uitzonderingen en garagecheck blijven gelden. Met live uit zijn start en stop gesimuleerd.

## Ritdiagnose (0.3.2)

Met **live uit** krijg je automatisch diagnosemeldingen. Zoek in het logboek naar **Ritdiagnose**. Verbind je telefoon met de auto en controleer na afloop de volgorde van verbinding, eerste bruikbare gps-meting, ritherkenning, verbreken en locatiecontrole. Bluetooth kan ook een ander apparaat zijn. Android Auto kan nog verbonden zijn nadat Bluetooth is weggevallen.

Een bruikbare meting is maximaal 90 seconden oud met een nauwkeurigheid van maximaal 45 meter. De afstand vanaf de eerste meting moet groter zijn dan 250 meter plus de onzekerheid van beide metingen. Per rit meldt de app hoogstens één afgekeurde gps-meting. Een latere geldige meting kan de rit alsnog bevestigen. Meldingen van dezelfde stap kunnen elkaar vervangen. Het logboek bewaart de volgorde zonder kenteken, Bluetooth-adres of coördinaten in de diagnoseregels.

## Dynamische gps (0.4.0)

Zet op Android bij de machtigingen van Home Assistant locatie op **Altijd toestaan** met nauwkeurige locatie. Kies in de Companion-app onder **Sensoren beheren → Locatiesensoren** voor achtergrondlocatie met exacte locatie en eenmalige nauwkeurige locatie. Laat hoge nauwkeurigheid bij aanvang uit en maak de Bluetooth- en zonefilters voor hoge nauwkeurigheid leeg. Schakel Bluetooth-verbinding en eventueel Android Auto in. Zorg dat meldingsopdrachten zijn toegestaan en dat Home Assistant ook onderweg bereikbaar is.

Zet in de configuratie van Parkeerhulp **dynamische_gps** aan, laat **live** uit en herstart. Bij een nieuwe verbinding vraagt Parkeerhulp via de ingestelde meldingsactie om 30 seconden. Na ritherkenning vraagt de app bij een geschatte snelheid onder 4 m/s om 5 seconden en bij duidelijke beweging boven 7 m/s weer om 30 seconden. Bij een verkeerslicht of in de file duurt de snelle stand maximaal twee minuten per vertraging. Daarna vraagt Parkeerhulp ook zonder nieuwe metingen weer 30 seconden aan. Pas na duidelijke beweging boven 7 m/s kan de snelle stand opnieuw ingaan. Bij een gedetecteerde aankomst vraagt de app een extra meting aan. Bij uitblijven daarvan gelden de bestaande eisen voor de laatste ritlocatie. Na de laatste verbinding vraagt de app om terugkeer naar normaal locatiegebruik.

Ook onbekende gekoppelde apparaten kunnen gps activeren. Kies bij de kentekenvraag **Negeren** voor accessoires die je wilt uitsluiten. Een nog verbonden accessoire kan de hoge nauwkeurigheid actief houden. De opdrachten wijzigen de gedeelde Companion-instellingen voor hoge nauwkeurigheid en het interval. Vermijd gelijktijdige aansturing door andere automatiseringen. Een verzonden opdracht bevestigt geen ontvangst. Controleer in de proefmodus de gps-metingen en na het uitstappen of de hoge nauwkeurigheid uit is. Bij een gemiste uitschakelopdracht kun je deze handmatig uitzetten.

## Kenteken invoeren (0.5.0)

Tik op de tekst van een nieuwe kentekenmelding of open Parkeerhulp via **Webinterface openen** in Home Assistant. Controleer het getoonde apparaat. Typ je kenteken met of zonder streepjes en tik op **Opslaan**. Voor een accessoire kies je **Dit apparaat negeren**. Bij Android Auto zonder herkende Bluetooth-auto geldt het kenteken alleen voor deze rit. De antwoordknop in de uitgeklapte melding blijft beschikbaar.

Het scherm toont de huidige open kentekenvraag. Een eerdere melding kan dus naar de nieuwste vraag leiden. Een al geopend formulier vervalt zodra de vraag wijzigt. De bevestiging geldt voor het kenteken. Controleer de aparte melding voor de parkeerstatus. Een oude vraag kan nog een koppeling opslaan, maar na tien minuten vervalt de parkeeropdracht.

## Gast aanmelden (0.6.0)

Vul bij **gastnaam** de naam in die je bij Stadsparkeren wilt opgeven voor gastparkeren. Laat dit veld leeg om de gastoptie uit te zetten. Parkeerhulp zoekt eerst het gekoppelde kenteken. Ontbreekt het en is Gast aanmelden beschikbaar, dan vult Parkeerhulp de ingestelde naam, het gekoppelde kenteken en de beschrijving Parkeerhulp in. De naam geldt voor alle gastacties. De portaalproef stopt voor de definitieve start en meldt of de gastgegevens zijn gecontroleerd. Test met een eigen, niet in het portaal geregistreerd kenteken en laat live uit. Bij live gebruik loopt de gastactie via je eigen account.

## Optioneel privélog op GitHub (vanaf 0.7.0)

Gebruik een aparte, lege privérepository. Maak op https://github.com/settings/personal-access-tokens/new een fine-grained token voor alleen die repository met Contents op Read and write. Vul github_repo in als eigenaar/repository en zet het token alleen in github_token in Home Assistant. Sla op en herstart. Houd ook je back-ups privé. Wis het token om de export uit te zetten en trek het in op GitHub.

Na circa 30 seconden verschijnt bij succes ‘Privélog bijgewerkt’ in het lokale logboek. Het bestand parkeerhulp/diagnose.log bevat maximaal 200 gebeurtenissen sinds de laatste appstart met UTC-tijden en vaste codes. Bij wijzigingen volgt een nieuwe commit. Eerdere versies blijven in de Git-geschiedenis en tijdstippen kunnen je ritpatroon verraden. Houd de repository privé. Bij storingen probeert de app opnieuw met oplopende wachttijd. Nog niet verzonden gebeurtenissen vervallen bij een herstart.

De codes live en proef geven de modus aan. verbinding en los betreffen de ritverbinding, verbonden betreft Home Assistant. start_ok en stop_ok horen bij de uitgevoerde actie, ook bij simulaties. Controleer bij twijfel altijd Mijn Stadsparkeren.
