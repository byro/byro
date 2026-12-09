# Gestaltung

Diese Seite legt die Farben der byro-Oberfläche fest. Sie gilt für byro
selbst, also für das Office und den Mitgliederbereich, für die Website
byro.info und für diese Dokumentation.

Die Website byro.info und diese Dokumentation nutzen diese Farben bereits,
auch den [Dunkelmodus](#dunkelmodus). In byro selbst sind sie der Zielzustand:
Es hat bisher nur eine helle Oberfläche und setzt noch nicht jede Farbe dieser
Seite um. Die Umsetzung dort ist für 2027 geplant, zusammen mit dem
Bootstrap-Upgrade.

<!-- migration note (Farbsystem): src/byro/static/office/scss/_variables.scss
setzt die Festlegungen dieser Seite noch nicht vollständig um. Erfolg zeigt dort
noch auf das Markenblau, es fehlen #1F7543, #A8560B, #56616B und #7A8591, und
#343A40, #FFD740 und #FF6E40 sind noch in Gebrauch. Diese Notiz entfernen,
sobald der Code angepasst ist. -->

## Grundfarben

| Rolle | Farbe | Verwendung |
|---|---|---|
| Marke / Information | `#005DA5` | Hauptaktionen, Links, aktive Navigation |
| Erfolg | `#1F7543` | erfolgreiche und abgeschlossene Vorgänge |
| Warnung | `#FFA14F` | Warnflächen |
| Warnung dunkel | `#A8560B` | Warnsymbole und, falls nötig, Warntext |
| Fehler / Gefahr | `#C60009` | Fehler und destruktive Aktionen |

Normale Hauptaktionen sind blau. Grün kennzeichnet nur die Rückmeldung, dass
etwas erfolgreich war, und keine gewöhnliche Aktion.

Auf dem hellen Orange `#FFA14F` steht immer dunkle Schrift (`#212529`), nie
weiße: Weiß erreicht darauf nur einen Kontrast von 2,0:1. Für Symbole und Text
in Warnfarbe auf hellem Grund dient `#A8560B`.

## Hintergründe und Linien

| Rolle | Farbe | Verwendung |
|---|---|---|
| Inhaltsbereich | `#FFFFFF` | Hintergrund der Seiten |
| Kopfzeile und Seitenleiste | `#F8F9FA` | Hintergrund von Kopfzeile und Seitenleiste |
| Markenfläche hell | `#CCDFED` | Dashboard-Kacheln, aktive Navigation, Hover in der Seitenleiste |
| Dezente Trennlinien und Rahmen | `#DAE0E4` | Trennlinien, Tabellen, Rahmen ohne Bedienfunktion |
| Rahmen von Eingabefeldern | `#7A8591` | Begrenzung von Eingabefeldern und Auswahllisten |

`#CCDFED` entspricht 20 % Markenblau auf Weiß.

`#DAE0E4` ist für Eingabefelder zu hell: Gegen Weiß erreicht es nur 1,3:1,
die Begrenzung eines Bedienelements braucht aber mindestens 3:1. Deshalb haben
Eingabefelder mit `#7A8591` eine eigene Rahmenfarbe.

## Schriftfarben

| Rolle | Farbe | Verwendung |
|---|---|---|
| Standardtext | `#212529` | Fließtext, Überschriften, Navigation, Beschriftungen |
| Gedämpfter Text | `#56616B` | Hilfetexte, Zusatzinformationen, Metadaten |

Eine eigene Farbe für die Navigation gibt es nicht; das frühere `#343A40`
entfällt. Der aktive Menüpunkt erscheint in Markenblau auf `#CCDFED` und mit
etwas kräftigerer Schrift. Links im Inhaltsbereich sind blau.

In Meldungen wird kein gedämpfter Text verwendet, siehe unten.

## Meldungen

Meldungen sind die Hinweise, die byro nach einer Aktion oben auf der Seite
anzeigt. Ihr Hintergrund ist 20 % der jeweiligen Grundfarbe auf Weiß, als
feste Farbe hinterlegt. Alle Texte darin verwenden `#212529`, auch
Zusatztexte.

| Meldung | Hintergrund | Text | Symbol |
|---|---|---|---|
| Information | `#CCDFED` | `#212529` | `#005DA5` |
| Erfolg | `#D2E3D9` | `#212529` | `#1F7543` |
| Warnung | `#FFECDC` | `#212529` | `#A8560B` |
| Fehler | `#F4CCCE` | `#212529` | `#C60009` |

Jede Meldung hat zusätzlich ein Symbol oder eine eindeutige Beschriftung.
Erfolgsgrün und Fehlerrot sind fast gleich hell und lassen sich bei einer
Rot-Grün-Sehschwäche allein über die Farbe kaum unterscheiden.

## Buttons und Kennzeichnungen

Die Farbe eines Buttons richtet sich nach seiner Funktion:

| Funktion | Gestaltung | Beispiel |
|---|---|---|
| Hauptaktion | Markenblau | Speichern |
| Nebenaktion | neutral | Abbrechen, Zurück |
| destruktive Aktion | Fehlerrot | Löschen |

Grün ist für Buttons nicht vorgesehen; es kennzeichnet die Rückmeldung über
einen Erfolg.

Badges und Zähler, zum Beispiel „Nicht eingerichtet“ oder die Anzahl offener
Vorgänge in der Seitenleiste, bekommen die Farbe ihrer Bedeutung. Daraus wird
nicht automatisch eine Warnung.

## Zeitleiste

Die Zeitleiste eines Mitglieds unterscheidet Einträge nach Art. Diese Farben
sind eine eigene Kategoriepalette und keine Statusfarben:

| Art | Farbe |
|---|---|
| Vorgänge | `#2F96EA` |
| Finanzen | `#31E843` |
| Mail | `#E8BD31` |
| Dokument | `#E83199` |

## Dunkelmodus

Im Dunkelmodus wird der Standardtext `#212529` zum Hintergrund. Als Schrift
dient nicht Weiß, sondern das kühle Hellgrau `#DAE0E4`, das in der hellen
Oberfläche die Trennlinien bildet: Reines Weiß wirkt auf dem dunklen Grund
grell. Die übrigen Farben halten dieselben Kontrastgrenzen ein wie in der
hellen Oberfläche.

| Rolle | Hell | Dunkel |
|---|---|---|
| Inhaltsbereich | `#FFFFFF` | `#212529` |
| Kopfzeile und abgesetzte Flächen | `#F8F9FA` | `#1A1D20` |
| Markenfläche | `#CCDFED` | `#17364E` |
| Standardtext | `#212529` | `#DAE0E4` |
| Gedämpfter Text | `#56616B` | `#ADB5BD` |
| Links, Symbole, aktive Navigation | `#005DA5` | `#74B5E7` |
| Hintergrund von Hauptaktionen | `#005DA5` | `#005DA5` |
| Dezente Trennlinien und Rahmen | `#DAE0E4` | `#343A40` |
| Rahmen von Eingabefeldern | `#7A8591` | `#7A8591` |

Die dunkle Markenfläche `#17364E` ist 30 % Markenblau auf `#212529`, damit sie
sich vom dunklen Grund abhebt. `#74B5E7` hat denselben Farbton wie das
Markenblau, ist aber heller.

Markenblau `#005DA5` erreicht auf `#212529` nur 2,3:1. Im Dunkelmodus dient es
deshalb nur als Hintergrund von Hauptaktionen mit weißer Schrift, nicht für
Links, Text oder Symbole.

Helle Schrift auf dunklem Grund wirkt kräftiger als dunkle Schrift auf hellem
Grund. Überschriften werden im Dunkelmodus deshalb eine Stufe leichter gesetzt,
auf byro.info zum Beispiel mit der Schriftstärke 700 statt 750.

Statusfarben und Meldungen sind für den Dunkelmodus noch nicht festgelegt.

## Kontraste

Text braucht mindestens 4,5:1 gegen seinen Hintergrund, Symbole und
Begrenzungen von Bedienelementen mindestens 3:1 (WCAG 2.1, Stufe AA). Alle
Kombinationen dieser Seite halten diese Grenzen ein. Standardtext `#212529`,
gedämpfter Text `#56616B` und Markenblau `#005DA5` liegen auf jedem
Hintergrund deutlich darüber; die knappen Fälle sind:

- Der Rahmen von Eingabefeldern `#7A8591` erreicht auf Weiß 3,8:1 und auf der
  dunklen Markenfläche `#17364E` 3,3:1 — genug für die Begrenzung eines
  Bedienelements, mit wenig Reserve.
- `#A8560B` auf `#CCDFED` erreicht nur 3,8:1: genug für ein Symbol, nicht für
  Text.
- Weiße Schrift erreicht auf Erfolgsgrün `#1F7543` 5,7:1, den niedrigsten der
  Button-Werte (Markenblau 6,8:1, Fehlerrot 6,2:1).

Daraus folgen zwei Einschränkungen:

- Warntext in `#A8560B` steht nicht auf `#CCDFED`; dort reicht der Kontrast
  nur für ein Symbol.
- Eingabefelder stehen nicht auf `#CCDFED`; ihr Rahmen wäre dort nicht
  ausreichend erkennbar.

## Noch offen

- Hover-Farben und der Tastaturfokus werden an den tatsächlichen Komponenten
  geprüft und dann hier ergänzt.
- Statusfarben und Meldungen für den Dunkelmodus.
