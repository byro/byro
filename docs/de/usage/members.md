# Mitglieder

Diese Seite beschreibt die tägliche Arbeit mit Mitgliedsdatensätzen: suchen,
anlegen, bearbeiten, Ein- und Austritt, Dokumente sowie Export/Import und
Massenaktionen für viele Mitglieder gleichzeitig. Beiträge und
Zahlungsintervalle stehen auf einer eigenen Seite:
[Mitgliedschaften und Beiträge](memberships-and-fees.md).

!!! note
    Einige Felder, die auf den ersten Blick zum Kern gehören, stammen aus den
    mitgelieferten Plugins `byro.plugins.profile` (Spitzname, Geburtsdatum,
    Telefonnummer) und `byro.plugins.sepa` (Bankverbindung für
    SEPA-Lastschrift). Sie erscheinen wie Kernfelder in Formularen und Export,
    sind aber Plugins – wird eines deaktiviert, verschwinden die Felder.

## Mitgliederliste

„Mitglieder → Liste“ zeigt alle Mitglieder mit Suche und Filter:

* **Suche** durchsucht Name, Spitzname (aus dem Profil-Plugin) und die
  Mitgliedsnummer.
* **Filter**: Aktiv (Standard), Inaktiv, Negativer Saldo, Ausstehende
  Änderungsvorschläge, Noch nicht umgestellte Namen (siehe
  [Namen umstellen](#namen-umstellen)), Alle. „Aktiv“ bedeutet: mindestens eine Mitgliedschaft
  mit Beginn in der Vergangenheit und ohne Ende oder einem Ende in der
  Zukunft – das ist eine berechnete Eigenschaft, kein eigenes Feld, das du
  manuell setzt.
* **Sortierung**: Ein Klick auf einen Spaltenkopf sortiert nach dieser
  Spalte, ein zweiter Klick kehrt die Reihenfolge um. Mitgliedsnummern
  werden zuerst nach Länge sortiert, 2 steht also vor 10. Namen werden nach
  dem Feld „Name (Sortierreihenfolge)“ sortiert, bei leerem Feld nach dem
  vollen Namen. Aufsteigend nach Saldo sortiert stehen die größten
  Rückstände oben. Ohne gewählte Spalte stehen die neuesten Mitglieder oben.
  Filter, Suche und Seitenwechsel behalten die Reihenfolge bei.

Dieselbe Suche steht als Autovervollständigung an anderen Stellen im Office
zur Verfügung, zum Beispiel um beim Bankimport eine Zahlung einem Mitglied
zuzuordnen (siehe die Finanzen-Seite, sobald sie entsteht).

## Mitglied anlegen

„Mitglieder → Hinzufügen“ zeigt genau die Felder, die unter
[Einstellungen → Registrierungsformular](../administration/settings.md#registrierungsformular)
konfiguriert sind – Kernfelder, Mitgliedschaftsfelder, Profil-Plugin-Felder
und optional der PGP-Fingerabdruck, in der dort festgelegten Reihenfolge.
Pflichtfelder aus dieser Konfiguration lassen sich nicht überspringen; die
Mitgliedsnummer wird mit dem nächsten freien numerischen Wert vorbelegt, du
kannst sie aber durch einen beliebigen Text ersetzen.

Die Gruppe „Name“ fragt die Namensfelder des Kontakttyps ab: Vorname(n) und
Familienname bei einer Person (eines der beiden genügt, etwa bei einem
einteiligen Namen), den Namen der Organisation bei einer Organisation, die
Bezeichnung der Rolle bei einer Rolle. Ist der Kontakttyp Teil des
Formulars, zeigt die Seite nur die Felder des gewählten Typs; ohne
JavaScript zeigt sie alle vier, und byro lehnt Werte ab, die nicht zum
gewählten Typ gehören. Ist der Kontakttyp nicht Teil des Formulars, werden
neue Mitglieder als Personen angelegt. Der vollständige Name darf
einschließlich des Leerzeichens zwischen Vor- und Familienname höchstens
100 Zeichen lang sein; byro kürzt ihn nie.

Beim Speichern:

1. Das Mitglied und seine erste Mitgliedschaft (Beginn, Intervall, Beitrag)
   werden angelegt.
2. Ist eine Willkommensvorlage konfiguriert (siehe
   [Einstellungen → Allgemein](../administration/settings.md#allgemein)) und
   hat das Mitglied eine E-Mail-Adresse, landet eine Willkommensmail im
   Postausgang – inklusive automatisch eingefügtem Link zur persönlichen
   [Mitgliederseite](member-page.md#zugang).
3. Ist eine interne Willkommensvorlage konfiguriert, geht eine entsprechende
   Mail an die Benachrichtigungsadresse.
4. Wurde beim Anlegen ein PGP-Fingerabdruck angegeben, versucht byro sofort,
   den passenden Schlüssel von den konfigurierten Keyservern zu importieren
   (siehe [PGP-Mailverschlüsselung](../administration/pgp.md#fingerabdrucke-aus-mitgliedsantragen)).

Mails landen immer im Postausgang zur Prüfung, nie werden sie direkt
verschickt.

## Die Mitgliedsansicht

Ein Mitglied öffnen zeigt mehrere Reiter:

| Reiter | Inhalt |
|---|---|
| Dashboard | Mitgliedsdauer, aktuelle Mitgliedschaft, Verjährungsstand, Kacheln von Plugins (z. B. PGP-Warnungen) |
| Daten | Kernfelder, alle Mitgliedschaften, neue Mitgliedschaft anlegen, Profil-Plugin-Felder, Änderungsvorschläge |
| Zeitleiste | zusammengeführter Verlauf aus Finanzen, Mails, Vorgängen und Dokumenten |
| Finanzen | Buchungen dieses Mitglieds (siehe die Finanzen-Seite, sobald sie entsteht) |
| Vorgänge | Austritt, Saldenkorrektur, Willkommensmail (siehe unten) |
| Mails | an dieses Mitglied gesendete Mails (siehe die Kommunikations-Seite, sobald sie entsteht) |
| PGP | Mitgliedsschlüssel verwalten (siehe [PGP-Mailverschlüsselung](../administration/pgp.md#mitgliedsschlussel)) |
| Dokumente | Dokumente dieses Mitglieds hoch- und herunterladen (siehe unten) |
| Log | Audit-Log-Einträge zu diesem Mitglied |
| Offenlegung | einzelne Datenoffenlegung (siehe unten) |

### Mitgliedsdaten ändern

Im Reiter „Daten“ ist jeder Abschnitt (Kerndaten, jede einzelne
Mitgliedschaft, neue Mitgliedschaft, jedes Profil-Plugin) ein eigenes
Formular; nur geänderte Formulare werden beim Speichern übernommen.

**Namen:** Das Formular der Kerndaten zeigt die vier Namensfelder; nur die
Felder des Kontakttyps bilden den Namen. Ein Wechsel des Kontakttyps braucht
einen Namen für den neuen Typ, die Felder des bisherigen Typs werden dabei
im selben Schritt geleert. Wer alle Namensfelder leert, ohne den Kontakttyp
zu wechseln, entfernt den Namen – das geht nur hier, nicht über die API oder
den CSV-Import. Hat sich der vollständige Name tatsächlich geändert und ist
ein Sortiername oder ein Name für die direkte Ansprache eingetragen, bittet
byro darum, beide zu prüfen; byro ändert sie nie selbst. Bei einem Mitglied,
dessen Name noch nicht umgestellt ist, zeigt das Formular keine Namensfelder,
sondern einen Hinweis mit der Schaltfläche „Namen umstellen“ (siehe unten).

**Änderungsvorschläge prüfen:** Hat das Mitglied über die
[Mitgliederseite](member-page.md) Änderungen an seinen eigenen Daten
vorgeschlagen, erscheinen sie hier zur Annahme oder Ablehnung. Nichts wird
automatisch übernommen. Ein angenommener PGP-Fingerabdruck-Vorschlag löst
sofort einen Keyserver-Import aus; eine ungültige Fingerabdruck-Eingabe wird
mit einer Fehlermeldung abgelehnt, statt übernommen zu werden. Ein
vorgeschlagener Name ist freier Text und lässt sich nicht annehmen: Ändere
die Namensfelder selbst und schließe den Vorschlag dann mit „Erledigt“.
„Erledigt“ und „Ablehnen“ schließen einen Namensvorschlag nur, wenn er noch
das enthält, was die Seite angezeigt hat; ihre Protokolleinträge enthalten
den Namen nicht.

### Namen umstellen

Bevor es die getrennten Namensfelder gab, speicherte byro jeden Namen in
einem einzigen Feld. Das Update behält jeden dieser Namen genau so bei, bei
Personen, Organisationen und Rollen gleichermaßen, und byro zeigt ihn weiter
an. Nichts wird automatisch aufgeteilt. Der Filter „Noch nicht umgestellte
Namen“ der Mitgliederliste zeigt die Mitglieder, deren Name noch aus diesem
Feld stammt.

„Namen umstellen“ im Reiter „Daten“ zeigt den bisherigen Namen und fragt den
Kontakttyp und dessen Namensfelder ab. „Vorschau anzeigen“ zeigt bisherigen
und neuen Namen; gespeichert ist dann noch nichts. „Übernehmen“ speichert
die Namensfelder und entfernt den bisherigen Namen in einem Schritt;
„Abbrechen“ lässt alles, wie es war. Haben sich bisheriger Name oder
Kontakttyp des Mitglieds seit der Vorschau geändert, wird nichts gespeichert
und die Vorschau erscheint erneut.

Über den [CSV-Import](#import) oder die [API](../development/api.md) wird
ein bisheriger Name nur durch genau denselben Namen ersetzt (Leerzeichen am
Anfang und Ende zählen nicht), und nur wenn alle Namensfelder des Kontakttyps
angegeben sind; ein leerer Familienname gilt als angegeben. Eine abweichende
Schreibweise braucht die Vorschau im Office.

### Ein-/Austritt

Im Reiter „Vorgänge“ hat jede aktuell laufende Mitgliedschaft ein Formular
„Mitgliedschaft beenden“ (nur das Enddatum ist editierbar). Nach dem Speichern:

* die Mitgliedschaft bekommt das angegebene Enddatum,
* offene Forderungen werden neu berechnet,
* ist eine Austrittsvorlage (Mitglied bzw. intern) konfiguriert, landet eine
  entsprechende Mail im Postausgang.

Es gibt keine Funktion, eine Mitgliedschaft rückgängig zu beenden, außer das
Enddatum wieder zu leeren.

### Saldenkorrektur

Ebenfalls im Reiter „Vorgänge“: die Kontokorrektur für dieses Mitglied, mit
zwei Gründen:

* **Anfangssaldo**: für eine Migration in byro, wenn ein Mitglied bereits
  einen Saldo aus der Zeit vor byro mitbringt.
* **Beitrag erlassen**: senkt eine bestehende Schuld; der Betrag muss die
  Schuld verringern (im relativen Modus negativ, im absoluten Modus kleiner
  als der aktuelle Saldo), sonst weist byro die Eingabe zurück.

Beträge lassen sich relativ (addieren/subtrahieren) oder absolut (Zielsaldo)
eingeben. Details zum Kontenmodell dahinter stehen auf der Finanzen-Seite,
sobald sie entsteht.

### Willkommensmail erneut erstellen

Ebenfalls im Reiter „Vorgänge“: „Willkommensmail erstellen“ legt eine neue
Willkommensmail für dieses Mitglied in den Postausgang, zum Beispiel nach
einer geänderten E-Mail-Adresse oder wenn das Mitglied beim Anlegen noch
keine hatte. Die Mail entsteht aus der Willkommensvorlage und den aktuellen
Daten des Mitglieds, einschließlich der Angaben von Plugins (etwa dem Link zur
[Mitgliederseite](member-page.md#zugang)). Wie jede Mail an ein Mitglied ist
sie an das Mitglied adressiert und geht an die Adresse, die es beim Versand
hat. An die Benachrichtigungsadresse geht keine Mail.

Die Aktion gibt es nur für Mitglieder, nicht für externe Kontakte, und nur,
wenn eine Willkommensvorlage konfiguriert ist. Hat das Mitglied keine gültige
E-Mail-Adresse, erstellt byro keine Mail und zeigt einen Fehler an. Jede so
erstellte Willkommensmail wird im Log des Mitglieds festgehalten.

### Dokumente

Der Reiter „Dokumente“ lädt Dateien direkt für dieses Mitglied hoch (Titel,
Datum, Kategorie – die Kategorien kommen aus dem Core und installierten Apps
und Plugins –, Richtung eingehend/ausgehend/sonstig) und listet die bereits
vorhandenen. Mehr zum allgemeinen Dokumentensystem (Versand als Mailanhang,
Kategorien im Detail) auf der Dokumente-Seite, sobald sie entsteht.

Ein Dokument ohne Datum (möglich zum Beispiel bei Dokumenten, die ein Plugin
angelegt hat) bleibt in dieser Liste. In der Zeitleiste erhält es keinen
eigenen Dokumenteintrag, weil ein Datum für die zeitliche Einordnung fehlt.
Wurde der Upload protokolliert, erscheint dieser Log-Eintrag weiterhin mit
dem Zeitpunkt des Uploads in der Zeitleiste.

### Datenoffenlegung

„Offenlegung“ erzeugt eine einzelne Auskunftsmail für dieses Mitglied (Inhalt:
alle gespeicherten Daten) und legt sie in den Postausgang. Für viele
Mitglieder gleichzeitig siehe „Massenaktionen“ unten.

## Export

„Mitglieder → Liste → Export“ exportiert die aktuell gefilterten Mitglieder
(gleiche Filter wie die Liste, plus „Alle“) als CSV, wahlweise mit Komma
(Standard) oder Semikolon (für deutsche Windows-Excel-Versionen: Dezimalkomma
statt -punkt). Du wählst dabei einzeln, welche Felder exportiert werden –
vorbelegt sind die Felder, die auch im Registrierungsformular erscheinen.
Kein XLSX-Export.

## Import

„Mitglieder → Liste → Import“ liest eine CSV-Datei (dieselben zwei Formate wie
der Export) und ordnet Spalten anhand ihrer **Kopfzeile** (exakter Text der
Feldbezeichnung) automatisch Feldern zu; passt eine Spalte zu keinem Feld,
bricht der Import mit einer Fehlermeldung ab, bevor irgendetwas geschrieben
wird.

* Eine Spalte für die interne Datenbank-ID aktualisiert ein **bestehendes**
  Mitglied statt ein neues anzulegen.
* Spalten für Saldo und letzten Beitragszeitpunkt legen bei **neuen**
  Mitgliedern einen Anfangssaldo an (beide Spalten müssen zusammen vorhanden
  sein).
* Neue Mitglieder ohne Mitgliedschaftsspalten werden ohne Mitgliedschaft
  angelegt.
* Die Namensspalten (Vorname(n), Familienname, Name der Organisation,
  Bezeichnung der Rolle) und der Kontakttyp werden zeilenweise nach denselben
  Regeln wie im Office übernommen. Eine Zeile ohne Namenswerte lässt den
  Namen unverändert.
* Die Spalte „Name“ wird aus den Namensfeldern berechnet. Sie darf
  unverändert wieder importiert werden, etwa aus einem Export; jeder andere
  Wert bricht den Import ab.
* Ein Import entfernt nie einen vorhandenen Namen und wechselt den
  Kontakttyp nie zu einem ohne Namen. Eine Datei, die vor der Umstellung
  eines Namens exportiert wurde, lässt sich danach deshalb nicht mehr
  importieren: Exportiere erneut.
* Fehlermeldungen nennen Zeile (die Kopfzeile ist Zeile 1) und Spalte; vom
  Import bleibt dann nichts übrig.

Um Namen per CSV umzustellen, exportiere die Mitglieder mit dem Filter
„Noch nicht umgestellte Namen“ und den Spalten für die interne Datenbank-ID,
den Namen, den Kontakttyp und die Namensfelder, trage die Namensfelder ein
und importiere die Datei. Lass die berechneten Spalten „Mitglied aktiv?“,
„Kontostand“ und „Letzter Zeitpunkt einer Beitragstransaktion“ weg; sie sind
nicht für den Import bestehender Mitglieder gedacht.

## Massenaktionen

* **Salden generieren** (`Mitglieder → Liste → Salden`): erzeugt für alle
  Mitglieder mit aktiver Mitgliedschaft einen Saldo über einen gewählten
  Zeitraum und legt optional Erinnerungsmails für Mitglieder, deren
  Fehlbetrag größer als ein einstellbarer Schwellwert ist, in den
  Postausgang. Ein leerer Schwellwert zählt als 0, Mitglieder mit Saldo 0
  oder Guthaben bekommen also keine Erinnerung. Betreff und
  Text der Erinnerung kommen aus der Vorlage der Saldo-Erinnerung und
  lassen sich für jeden Lauf ändern (siehe [Vorlagen](mails.md#vorlagen)).
  Läuft synchron beim Absenden des Formulars. Kann für ein einzelnes
  Mitglied kein Saldo erzeugt werden, etwa weil er einen bestehenden Saldo
  überlappen würde, wird das Mitglied gezählt und übersprungen, und der
  Lauf geht mit den übrigen Mitgliedern weiter. Bricht ein nicht
  abgefangener Fehler den Lauf ab, werden die bis dahin erzeugten Salden
  und Erinnerungsmails zurückgerollt; es bleibt kein teilweise
  verarbeiteter Lauf zurück.
* **Datenoffenlegung für alle** (`Mitglieder → Liste → Offenlegung`): erzeugt
  für **alle aktuell gefilterten** Mitglieder eine Auskunftsmail im
  Postausgang – prüfe vorher den gesetzten Filter.
* **Saldenauffrischung** (Button auf der Mitgliederliste): berechnet die
  Salden aller Mitglieder im Hintergrund neu; läuft nur einmal gleichzeitig,
  ein zweiter Klick während des Laufs meldet das nur.

## Referenz: Kontakttyp

Jedes Mitglied hat einen Kontakttyp (Person, Organisation, Rolle). Er legt
fest, welche Namensfelder den Namen bilden: Vorname(n) und Familienname bei
einer Person, der Name der Organisation bei einer Organisation, die
Bezeichnung der Rolle bei einer Rolle. Auf Berechtigungen wirkt er sich nicht
aus.
