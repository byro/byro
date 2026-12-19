# Plugin: Custom member data

Most groups will need to save more data about their members than byro does by
default.

## General

You can save custom member data via a special model class, which **must**
reference `byro.members.Member` in a OneToOne relation, and the related name
**must** start with "profile".

Once you have generated this plugin (and have added the migrations, and run
them), byro will discover the profile on its own, generate the fitting forms
for members' profile pages, and offer you to include it when configuring your
registration form. Profile fields the database requires (`NOT NULL` without a
default) are always part of the registration form and cannot be removed from
it, so prefer nullable fields or fields with a default.

## The Profile class

If you want to track, for example, if a member has agreed to receive your
newsletter, you'd add a `models.py` file to your plugin, and put this inside:

```python
from annoying.fields import AutoOneToOneField
from django.db import models

class NewsletterProfile(models.Model):
    member = AutoOneToOneField(
        to='members.Member',
        on_delete=models.CASCADE,
        related_name='profile_shack',
    )
    receives_newsletter = models.BooleanField(default=True)

    def get_member_data(self):
         return [
            "You have opted in to receive our newsletter." if self.receives_newsletter else "",
         ]
```

Members will receive occasional emails with all data that is saved about them –
you can either return a list of strings, or a list of tuples (of keys and
values, such as `("Has agreed to receive the newsletter", "True"))`. If you do
not implement this method, byro will display all relevant data from this
profile directly.

## The member name

`Member.name` is computed by the database from the name fields of the
member's contact type (`given_name`, `family_name`, `organization_name`,
`role_name`). For a name that is not converted yet, it returns the previous
name. Read it as before, but do not write it:

* `Member(name=...)`, `Member.objects.create(name=...)` and the creating path
  of `get_or_create()` or `update_or_create()` with `name` raise `TypeError`.
  `save(update_fields=[..., "name"])` and the updating path of
  `update_or_create(defaults={"name": ...})` raise `ValueError`.
* `member.name = ...` followed by `save()`, and `Member.objects.update(name=...)`,
  are ignored by Django without an error.

To change a name, let `Member.name_changes()` check the submitted name fields
and apply the result in one save:

```python
changes = member.name_changes({"given_name": "Anna", "family_name": "Müller"})
for field, value in changes.items():
    setattr(member, field, value)
member.save()
```

It raises `django.core.exceptions.ValidationError` keyed by field, for example
when the new name differs from a previous name that is not converted yet.
Writing the name fields directly skips these checks. An import that used
`Member.objects.update_or_create(number=..., defaults={"name": ...})`, as the
import command of byro-shackspace does, has to look up or create the member
without `name` and set the name through `name_changes()`.

`Member.get_fields()` offers the fields `member__given_name`,
`member__family_name`, `member__organization_name` and `member__role_name`.
`member__name` is read-only there: its `setter` raises `NotImplementedError`.

## Custom views

If you want to add an custom tab to a member's view related to your new
content, you'll have to write a simple view, add its url in your `urls.py`,
and register it in your `signals.py`:

```python
from django.dispatch import receiver
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from byro.office.signals import member_view


@receiver(member_view)
def newsletter_member_view(sender, signal, **kwargs):
    member = sender
    return {
        'label': _('Newsletter'),
        'url': reverse('plugins:byro_newsletter:members.newsletter', kwargs={'pk': member.pk}),
        'url_name': 'plugins:byro_newsletter',
    }
```

Every member will now have a tab with the label "Newsletter". You could also
add a general newsletter view to the sidebar:

```python
from django.dispatch import receiver
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from byro.office.signals import nav_event

@receiver(nav_event)
def newsletter_sidebar(sender, **kwargs):
    request = sender
    return {
        'icon': 'envelope-o',
        'label': _('Newsletter'),
        'url': reverse('plugins:byro_newsletter:dashboard'),
        'active': 'byro_newsletter' in request.resolver_match.namespace and 'member' not in request.resolver_match.url_name,
    }
```

If you set `'section': 'settings'` to put the entry into the "Settings"
submenu, it is only shown to superusers, and your plugin has to restrict the
view to superusers itself: see
[Settings entries are superuser only](../signals.md#settings-entries-are-superuser-only).

## Configuring your plugin

If you'd like to provide custom configuration options (for example, the name
or latest issue of your newsletter), you can add a special configuration
related model. If the model class inherits from `ByroConfiguration` and ends in
`Configuration`, it will be automatically added to the settings page:

```python
from django.db import models
from django.utils.translation import gettext_lazy as _

from byro.common.models.configuration import ByroConfiguration


class NewsletterConfiguration(ByroConfiguration):

    url = models.CharField(
        null=True, blank=True,
        max_length=300,
        verbose_name=_('Newsletter information URL'),
        help_text=_('e.g. https://foo.bar.de/news')
    )
```
