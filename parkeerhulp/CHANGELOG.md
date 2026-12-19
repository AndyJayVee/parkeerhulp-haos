## 0.10.0

- Actuele rit, parkeersessie, wachttijd en vragen in de webinterface, inclusief gps, verbindingsstatus en ov-telling. Het kentekenformulier blijft beschikbaar tijdens het verversen.

## 0.9.0

- Ov-herkenning in schaduwmodus met lokale vergelijking van OVapi-voertuigposities.
- Knop Was ov-rit, aparte controlevraag tot vijf bevestigde ov-ritten en een opvraagbare telling van correcties.

## 0.8.0

- Bij live gebruik is bevestigen nu standaard. Schakel automatisch_starten in voor bekende auto’s na een geslaagde proef.
- Bewegingsherkenning als vangnet, alarmmelding met één herinnering en een stopknop voor sessies via dit vangnet.

## 0.7.0

- Optioneel privélog op GitHub met vaste gebeurteniscodes. Lokale ritdiagnose ook in live modus zonder extra proefmeldingen.

## 0.6.0

- Optioneel gastparkeren bij een ontbrekend kenteken. Vul gastnaam in om dit te activeren. De portaalproef vermeldt of de gastoptie is gebruikt.

## 0.5.4

- Herken de welkomsttegel, klik de zone en het kenteken in de keuzelijsten aan en controleer beide selecties en de actieve blauwe startknop. De portaalproef stopt vóór de definitieve klik.

## 0.5.3

- Herken de startknop met pictogram of toegankelijk label, controleer op een open formulier en meld welk scherm de portaalproef blokkeert.
- Licht afgeronde hoeken voor het app-icoon.

## 0.5.2

- Portaalproef meldt de mislukte stap op de telefoon en in het logboek. Extra laadtijd voor het inlogscherm en de pagina na inloggen.

## 0.5.1

- Na twee minuten op 5 seconden vraagt Parkeerhulp weer 30 seconden aan, ook zonder nieuwe gps-metingen. Pas na duidelijk doorrijden kan een volgende vertraging de snelle stand activeren.

## 0.5.0

- Tik op de kentekenvraag om het invoerscherm in Home Assistant te openen. Na opslaan volgt een bevestiging.

## 0.4.1

- Parkeerblauw icoon met een felgroen vinkje.

## 0.4.0

- Optionele dynamische gps via Android Companion. Interval van 30 of 5 seconden, extra locatieverzoek bij aankomst en diagnose in proefmodus.

## 0.3.2

- Ritdiagnose in proefmodus met telefoonmeldingen en logboekregels voor Bluetooth, Android Auto, gps, rit en aankomst.

## 0.3.1

- Eigen Parkeerhulp-icoon in Home Assistant.

## 0.3.0

- Android Auto als extra ritsignaal, ook via USB. Een onbekende auto krijgt een kentekenkeuze per rit.

## 0.2.0

- Garagecontrole bij aankomst in live- en proefmodus. Bij twijfel kies je op je telefoon tussen Garage en Op straat.
- Drie gesimuleerde testritten via de gebeurtenis `parkeerhulp_garageproef` in proefmodus.
