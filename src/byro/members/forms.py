from datetime import timedelta

from django import forms
from django.core.exceptions import ValidationError
from django.db.models.fields.related import OneToOneRel
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _

from byro.common.forms.registration import DefaultDates, get_mandatory_fields
from byro.common.models import Configuration
from byro.mails.models import PGPKeySource
from byro.mails.pgp import import_member_key, normalize_fingerprint
from byro.mails.registration import PGP_REGISTRATION_FIELD, build_pgp_fingerprint_field
from byro.members.models import (
    NAME_FIELDS,
    NAME_PART_FIELDS,
    Member,
    MemberContactTypes,
    Membership,
    get_next_member_number,
)

MAPPING = {"member": Member, "membership": Membership}


class CreateMemberForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        config = Configuration.get_solo().registration_form or []
        by_name = {entry["name"]: entry for entry in config if "name" in entry}
        config = sorted(
            (field for field in config if field.get("position") is not None),
            key=lambda field: field["position"],
        )
        if config:
            # Fields the database requires are always asked for, even if an
            # older configuration does not contain them (see issue #335).
            for key in get_mandatory_fields():
                if by_name.get(key, {}).get("position") is None:
                    config.append(by_name.get(key, {"name": key}))
        profiles = {
            profile.related_model.__name__: profile.related_model
            for profile in Member._meta.related_objects
            if isinstance(profile, OneToOneRel) and profile.name.startswith("profile_")
        }
        # Without the contact type in the form, new members are persons.
        name_fields = (
            NAME_PART_FIELDS
            if any(
                field.get("name") == "member__member_contact_type" for field in config
            )
            else NAME_FIELDS[MemberContactTypes.PERSON]
        )
        for field in config:
            if field.get("name", "") == "member__name":
                # The name group asks for the name fields, never for the
                # computed name or the previous name.
                for name_field in name_fields:
                    self.build_field({"name": f"member__{name_field}"}, [])
                self.build_field({"name": "member__direct_address_name"}, [])
                self.build_field({"name": "member__order_name"}, [])
            else:
                self.build_field(field, profiles)

        if "member__number" in self.fields:
            self.fields["member__number"].initial = get_next_member_number()

    def get_date_initial(self, field):
        today = now().date()
        default = field["default_date"]
        if default == DefaultDates.TODAY:
            return today
        elif default == DefaultDates.BEGINNING_MONTH:
            return today.replace(day=1)
        elif default == DefaultDates.BEGINNING_MONTH_NEXT:
            return (today.replace(day=28) + timedelta(days=7)).replace(day=1)
        elif default == DefaultDates.BEGINNING_YEAR:
            return today.replace(day=1, month=1)
        elif default == DefaultDates.BEGINNING_YEAR_NEXT:
            return (today.replace(day=31, month=12) + timedelta(days=7)).replace(
                day=1, month=1
            )
        elif default == DefaultDates.FIXED_DATE:
            return field.get("default", None)

    def build_field(self, field, profiles):
        model_name = field["name"].split("__")[0]
        if field["name"] == PGP_REGISTRATION_FIELD:
            form_field = build_pgp_fingerprint_field()
            self.fields[field["name"]] = form_field
            return
        if model_name in MAPPING:
            model = MAPPING[model_name]
        else:
            model = profiles[field["name"].split("__")[0]]
        form_field = model._meta.get_field(field["name"].split("__")[-1]).formfield()
        form_field.model = model
        self.fields[field["name"]] = form_field
        if "default_date" in field:
            form_field.initial = self.get_date_initial(field=field)
        elif "default_boolean" in field:
            form_field.initial = field["default_boolean"]
        elif "default" in field:
            form_field.initial = field["default"]

    def clean(self):
        cleaned_data = super().clean()
        self.clean_name(cleaned_data)
        fingerprint = cleaned_data.get(PGP_REGISTRATION_FIELD)
        if fingerprint:
            try:
                cleaned_data[PGP_REGISTRATION_FIELD] = normalize_fingerprint(
                    fingerprint
                )
            except ValueError as e:
                self.add_error(PGP_REGISTRATION_FIELD, e)
        return cleaned_data

    def clean_name(self, cleaned_data):
        keys = {
            field: f"member__{field}"
            for field in NAME_PART_FIELDS
            if f"member__{field}" in cleaned_data
        }
        if not keys:
            return
        try:
            changes = Member().name_changes(
                {field: cleaned_data[key] for field, key in keys.items()},
                contact_type=cleaned_data.get("member__member_contact_type"),
            )
        except ValidationError as e:
            for field, messages in e.message_dict.items():
                key = f"member__{field}"
                self.add_error(key if key in self.fields else None, messages)
            return
        # Store only the cleaned name fields of the contact type.
        for field, key in keys.items():
            cleaned_data[key] = changes.get(field)

    def save(self):
        profiles = {
            profile.related_model.__name__: profile.related_model()
            for profile in Member._meta.related_objects
            if isinstance(profile, OneToOneRel) and profile.name.startswith("profile_")
        }
        member = Member()
        membership = Membership()

        for key, value in self.cleaned_data.items():
            if key == PGP_REGISTRATION_FIELD:
                continue
            model_name = key.split("__")[0]
            if model_name == "member":
                obj = member
            elif model_name == "membership":
                obj = membership
            else:
                obj = profiles[key.split("__")[0]]
            setattr(obj, key.split("__", maxsplit=1)[-1], value)
        member.save()
        member.refresh_from_db()
        membership.member = self.instance = member
        membership.save()
        for profile in profiles.values():
            profile.member = member
            profile.save()
        fingerprint = self.cleaned_data.get(PGP_REGISTRATION_FIELD)
        if fingerprint:
            import_member_key(member, fingerprint, PGPKeySource.KEYSERVER)


class MemberDataForm(forms.ModelForm):
    """The member fields on the data page of the office.

    Name changes go through ``Member.name_changes``; this is the one place
    where a name can be removed on purpose. A member whose name is not
    converted yet gets no name fields here: replacing the previous name has
    its own page with a preview."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name_changes = {}
        if self.instance.has_legacy_name:
            for field in NAME_PART_FIELDS:
                self.fields.pop(field, None)

    def clean(self):
        cleaned_data = super().clean()
        submitted = {}
        for field in NAME_PART_FIELDS:
            if field not in self.fields:
                continue
            if self.add_prefix(field) not in self.data:
                # A form opened before the name was converted has no name
                # fields. What was not submitted is never cleared.
                cleaned_data.pop(field, None)
            elif field in cleaned_data:
                submitted[field] = cleaned_data[field]
        try:
            self.name_changes = self.instance.name_changes(
                submitted,
                contact_type=cleaned_data.get("member_contact_type"),
                allow_clear=True,
            )
        except ValidationError as e:
            for field, messages in e.message_dict.items():
                self.add_error(field if field in self.fields else None, messages)
            return cleaned_data
        for field in submitted:
            cleaned_data[field] = self.name_changes.get(
                field, getattr(self.instance, field)
            )
        return cleaned_data

    def save(self, commit=True):
        for field, value in self.name_changes.items():
            setattr(self.instance, field, value)
        return super().save(commit)


class MemberNameTakeoverForm(forms.Form):
    """Replaces the previous name of a member by the name fields of a contact
    type. The previous name and contact type the page was shown with come
    back as hidden fields, so that a record changed in the meantime is
    noticed before saving."""

    previous_name = forms.CharField(
        widget=forms.HiddenInput, required=False, strip=False
    )
    previous_contact_type = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, member, **kwargs):
        kwargs.setdefault(
            "initial",
            {
                "member_contact_type": member.member_contact_type,
                "previous_name": member.legacy_name,
                "previous_contact_type": member.member_contact_type,
            },
        )
        super().__init__(*args, **kwargs)
        self.member = member
        self.changes = {}
        self.new_name = None
        fields = {
            "member_contact_type": Member._meta.get_field(
                "member_contact_type"
            ).formfield()
        }
        for field in NAME_PART_FIELDS:
            fields[field] = Member._meta.get_field(field).formfield()
        self.fields = {**fields, **self.fields}

    def clean(self):
        cleaned_data = super().clean()
        contact_type = cleaned_data.get("member_contact_type")
        if contact_type not in NAME_FIELDS:
            return cleaned_data
        own_fields = NAME_FIELDS[contact_type]
        if not any(cleaned_data.get(field) for field in own_fields):
            self.add_error(
                own_fields[0], _("Enter the name for the selected contact type.")
            )
            return cleaned_data
        try:
            self.changes = self.member.name_changes(
                {field: cleaned_data.get(field) for field in NAME_PART_FIELDS},
                contact_type=contact_type,
                allow_rename=True,
            )
        except ValidationError as e:
            for field, messages in e.message_dict.items():
                self.add_error(field if field in self.fields else None, messages)
            return cleaned_data
        self.new_name = Member.compose_name(contact_type, cleaned_data)
        return cleaned_data
