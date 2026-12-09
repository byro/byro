# Design

This page defines the colors of the byro user interface. It applies to byro
itself, that is the Office and the member area, to the byro.info website and to
this documentation.

The byro.info website and this documentation already use these colors,
including the [dark mode](#dark-mode). In byro itself they are the target
state: it so far only has a light interface and does not yet implement every
color on this page. The rollout there is planned for 2027, together with the
Bootstrap upgrade.

<!-- migration note (color system): src/byro/static/office/scss/_variables.scss
does not fully implement this page yet. Success still points to the brand
blue there, #1F7543, #A8560B, #56616B and #7A8591 are missing, and #343A40,
#FFD740 and #FF6E40 are still in use. Remove this note once the code has been
updated. -->

## Base colors

| Role | Color | Used for |
|---|---|---|
| Brand / information | `#005DA5` | primary actions, links, active navigation |
| Success | `#1F7543` | successful and completed operations |
| Warning | `#FFA14F` | warning surfaces |
| Warning dark | `#A8560B` | warning icons and, if needed, warning text |
| Error / danger | `#C60009` | errors and destructive actions |

Ordinary primary actions are blue. Green only marks the feedback that
something succeeded, not an ordinary action.

Text on the light orange `#FFA14F` is always dark (`#212529`), never white:
white only reaches a contrast of 2.0:1 there. Icons and text in the warning
color on a light background use `#A8560B`.

## Backgrounds and lines

| Role | Color | Used for |
|---|---|---|
| Content area | `#FFFFFF` | page background |
| Header and sidebar | `#F8F9FA` | background of the header and the sidebar |
| Light brand surface | `#CCDFED` | dashboard tiles, active navigation, hover in the sidebar |
| Subtle dividers and borders | `#DAE0E4` | dividers, tables, borders without a control function |
| Input field borders | `#7A8591` | borders of input fields and select boxes |

`#CCDFED` is 20 % brand blue on white.

`#DAE0E4` is too light for input fields: against white it only reaches 1.3:1,
while the boundary of a control needs at least 3:1. Input fields therefore
have their own border color, `#7A8591`.

## Text colors

| Role | Color | Used for |
|---|---|---|
| Default text | `#212529` | body text, headings, navigation, labels |
| Muted text | `#56616B` | help texts, additional information, metadata |

There is no separate navigation color; the former `#343A40` is dropped. The
active menu item is shown in brand blue on `#CCDFED` with a slightly bolder
font. Links in the content area are blue.

Messages do not use muted text, see below.

## Messages

Messages are the notices byro shows at the top of the page after an action.
Their background is 20 % of the respective base color on white, stored as a
fixed color. All text in them uses `#212529`, including secondary text.

| Message | Background | Text | Icon |
|---|---|---|---|
| Information | `#CCDFED` | `#212529` | `#005DA5` |
| Success | `#D2E3D9` | `#212529` | `#1F7543` |
| Warning | `#FFECDC` | `#212529` | `#A8560B` |
| Error | `#F4CCCE` | `#212529` | `#C60009` |

Every message also has an icon or an unambiguous label. Success green and
error red are almost equally light and are hard to tell apart by color alone
with red-green color vision deficiency.

## Buttons and labels

The color of a button follows its function:

| Function | Style | Example |
|---|---|---|
| Primary action | brand blue | Save |
| Secondary action | neutral | Cancel, Back |
| Destructive action | error red | Delete |

Green is not used for buttons; it marks the feedback about a success.

Badges and counters, for example "Not configured" or the number of open items
in the sidebar, get the color of their meaning. They do not automatically
become a warning.

## Timeline

A member's timeline distinguishes entries by type. These colors are a
separate category palette, not status colors:

| Type | Color |
|---|---|
| Operations | `#2F96EA` |
| Finance | `#31E843` |
| Mail | `#E8BD31` |
| Document | `#E83199` |

## Dark mode

In dark mode, the default text color `#212529` becomes the background. The
text is not white but the cool light gray `#DAE0E4`, which forms the dividers
in the light interface: pure white looks glaring on the dark background. The
other colors meet the same contrast thresholds as in the light interface.

| Role | Light | Dark |
|---|---|---|
| Content area | `#FFFFFF` | `#212529` |
| Header and set-off areas | `#F8F9FA` | `#1A1D20` |
| Brand surface | `#CCDFED` | `#17364E` |
| Default text | `#212529` | `#DAE0E4` |
| Muted text | `#56616B` | `#ADB5BD` |
| Links, icons, active navigation | `#005DA5` | `#74B5E7` |
| Background of primary actions | `#005DA5` | `#005DA5` |
| Subtle dividers and borders | `#DAE0E4` | `#343A40` |
| Input field borders | `#7A8591` | `#7A8591` |

The dark brand surface `#17364E` is 30 % brand blue on `#212529`, so that it
stands out from the dark background. `#74B5E7` has the same hue as the brand
blue, but is lighter.

Brand blue `#005DA5` only reaches 2.3:1 on `#212529`. In dark mode it is
therefore only used as the background of primary actions with white text, not
for links, text or icons.

Light text on a dark background looks heavier than dark text on a light
background. Headings are therefore set one step lighter in dark mode, on
byro.info for example with a font weight of 700 instead of 750.

Status colors and messages are not defined for dark mode yet.

## Contrast

Text needs at least 4.5:1 against its background, icons and the boundaries of
controls at least 3:1 (WCAG 2.1, level AA). All combinations on this page meet
these thresholds. Default text `#212529`, muted text `#56616B` and brand blue
`#005DA5` stay clear of the limit on every background; the tight cases are:

- The input field border `#7A8591` reaches 3.8:1 on white and 3.3:1 on the
  dark brand surface `#17364E` — enough for a control boundary, with little
  margin.
- `#A8560B` on `#CCDFED` reaches only 3.8:1: enough for an icon, not for text.
- White text reaches 5.7:1 on success green `#1F7543`, the lowest of the
  button colors (6.8:1 on brand blue, 6.2:1 on error red).

Two restrictions follow:

- Warning text in `#A8560B` is not placed on `#CCDFED`; the contrast there is
  only sufficient for an icon.
- Input fields are not placed on `#CCDFED`; their border would not be
  sufficiently visible there.

## Still open

- Hover colors and the keyboard focus will be checked on the actual
  components and then added here.
- Status colors and messages for dark mode.
