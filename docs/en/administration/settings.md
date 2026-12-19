# Settings

This page describes the application-internal settings under "Settings" in
the Office. User accounts and login have their own page:
[Users and login](users-and-login.md). Your personal API token and your own
MFA setup are not part of "Settings" - they are reachable from your user
menu instead, see [My account](../usage/account.md) in the user guide.

The "Settings" menu sits below "Mails" in the sidebar and is **only shown to
superusers**. Staff accounts neither see it nor can they open its pages
directly (see [Permission model](users-and-login.md#permission-model)).
Sections that are restricted this way are marked **superuser only** below.
"About" is a separate sidebar entry right below it and available to every
account.

## Initial setup

**Superuser only.** Right after installation, as long as the required fields
are missing (see [First login](users-and-login.md#first-login)), byro asks a
superuser for three things:

- **Association name**,
- **sender address** for mail byro sends on the association's behalf,
- **notification address** byro sends administrative notices to.

Only then does byro move on to the registration form setup (see below) and
the rest of the Office becomes usable.

## General

**Superuser only.** The general settings (`settings/`) combine several forms
on one page: the association configuration itself plus, where installed, PGP
(see [PGP email encryption](pgp.md)) and configuration models plugins contribute
through `ByroConfiguration` (see
[Custom member data](../development/plugins/member-data.md)) - each plugin
can add its own section to this page this way.

The association configuration itself covers:

- **Association name, address, URL**,
- **Statute of limitations in months** (`liability_interval`): up to what
  age a member's outstanding fees can still be claimed,
- **Accounting start** (`accounting_start`): an optional date fees are
  billed from retroactively - useful when an organization was migrated to
  byro later and older, unpaid fees should not become due retroactively,
- **Language** and **currency** (code, symbol, symbol before/after the
  amount, cent display); a new installation starts with `EUR` and `€`,
- **External base URL** (`public_base_url`): only needed if public member
  pages should be reachable under a different base URL than the rest of
  byro; otherwise leave it empty.
- **Sender and notification address** (the same fields as in the initial
  setup, changeable here),
- **Footer of mails to members** (see below),
- **Default sort order** and **default form of address** for members (first
  or last name part first), with an action to apply them retroactively to
  every existing member.

The mail templates byro uses for the mails it generates are not chosen here;
byro assigns them itself (see [Templates](../usage/mails.md#templates)).

### Footer of mails to members

byro adds this text below every mail to a member or to every member,
separated by an empty line. Line breaks at the end of the mail text are
removed first, so there is exactly one empty line between text and footer.
Mails to an address do not get it (see
[Members and addresses](../usage/mails.md#members-and-addresses)). The
footer is the complete closing block: if you want the signature separator
(two dashes and a space), it is part of the text. A new installation starts
with a greeting and the association data:

```text
Best regards
Your membership team

-- 
{association_name}
{association_address}
{association_url}
```

| Placeholder | Value |
| --- | --- |
| `{association_name}` | association name |
| `{association_address}` | association address |
| `{association_url}` | association URL |
| `{member_page_url}` | link to the member page of the member who receives the mail |

A setting that is not filled in stays empty, and empty lines at the end of
the footer are removed. A literal curly brace is written as `{{` or `}}`.
Saving checks the placeholders and shows an error for an unknown placeholder
or an invalid curly brace.

The footer is edited and sent in the organization's language, like the mail
templates. Changing it keeps the texts of the other languages. An empty
footer is turned off in every language; byro then adds nothing below the
mail text.

The default footer has no link to the member page. To send the link with
every mail to a member, add `{member_page_url}`. Up to this version byro
added a fixed notice with this link instead; after the update every
installation has the default footer shown above. If the footer cannot be
filled in when a mail is sent, byro sends the mail to nobody and shows an
error.

Every saved change is recorded in the audit log with the changed fields
(before/after) (see below); forms can exclude individual fields (for example
secrets) from this logging.

## Registration form

**Superuser only.** Under "Settings → Registration form" you decide which
fields are asked for when a new member is created: member and membership fields, every field
installed profile plugins contribute (for example `byro.plugins.profile`),
plus the PGP fingerprint entry. For each field you can set:

- its **position** in the form (empty = not shown, unless it is a required
  field),
- a **default value** (for date fields a relative default such as
  "beginning of the current month", for boolean fields true/false/no
  default),
- whether it is **required**. Fields the database would not leave empty
  anyway (`NOT NULL` with no default) automatically show up as required and
  cannot be removed from the form.

The name is a single entry, "Name"; in the form it asks for the name fields
of the contact type (see [Creating a member](../usage/members.md#creating-a-member)).

With no saved configuration, byro shows a sensible default (member number,
contact type, name, address, e-mail, fee start, interval, amount). The contact
type can be removed like the other fields. A configuration saved without the
contact type keeps its fields and positions; its form then creates persons
only, so add the contact type to register organizations or roles.

## About byro

The sidebar entry "About", directly below "Settings", shows the installed
byro version and the loaded plugins with their metadata (name, version,
description). It is available to every account with access to the Office,
not only to superusers.

## Audit log

**Superuser only.** "Settings → Log" shows the most recent audit log entries:
who changed what, when (member changes, settings, logins, plugin events, …). Every entry is
part of a **cryptographically chained hash chain** (each entry references
the previous one through a hash); entries can neither be deleted nor
modified afterwards through the application. The "Log" tab of a single
member stays available to staff. `/log/info` shows the current
chain head without requiring a login - an external party can use it to check
whether a copy of the chain they hold still matches the current state,
without signing in.

For a full, machine-readable export see the `export_logchain` management
command under
[Management commands](management-commands.md#auditing-and-export).

!!! note
    Failed password logins do **not** appear in the audit log (see
    [Sign-in behavior](users-and-login.md#sign-in-behavior)); it is not a
    tool for detecting login attempts, but a record of changes actually made
    and logins actually completed.
