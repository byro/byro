from decimal import Decimal

import pytest
from django.utils import translation
from django.utils.timezone import now

from byro.common.forms.registration import (
    DEFAULT_FIELDS,
    DefaultDates,
    RegistrationConfigForm,
    get_mandatory_fields,
)
from byro.common.models import Configuration
from byro.members.forms import CreateMemberForm
from byro.members.models import FeeIntervals, Membership

MANDATORY_FIELDS = ["membership__start", "membership__interval", "membership__amount"]


def positions(*keys):
    return {f"{key}__position": str(index + 1) for index, key in enumerate(keys)}


def test_mandatory_fields_are_the_required_membership_fields():
    assert get_mandatory_fields() == MANDATORY_FIELDS


@pytest.mark.django_db
def test_empty_config_preselects_default_fields(configuration):
    form = RegistrationConfigForm()

    for index, key in enumerate(DEFAULT_FIELDS):
        assert form.fields[f"{key}__position"].initial == index + 1
    assert form.fields["membership__end__position"].initial is None
    assert (
        form.fields["membership__start__default_date"].initial
        == DefaultDates.BEGINNING_MONTH
    )
    assert list(form.fields_extra)[: len(DEFAULT_FIELDS)] == DEFAULT_FIELDS
    mandatory = [key for key, info in form.fields_extra.items() if info[2]]
    assert mandatory == MANDATORY_FIELDS


@pytest.mark.django_db
def test_existing_config_appends_missing_mandatory_fields(configuration):
    configuration.registration_form = [
        {"name": "member__name", "position": 1},
        {"name": "member__email", "position": 2},
    ]
    configuration.save()

    form = RegistrationConfigForm()

    assert form.fields["membership__start__position"].initial == 3
    assert form.fields["membership__interval__position"].initial == 4
    assert form.fields["membership__amount__position"].initial == 5
    assert form.fields["member__number__position"].initial is None
    assert (
        list(form.fields_extra)[:5]
        == ["member__name", "member__email"] + MANDATORY_FIELDS
    )


@pytest.mark.django_db
def test_mandatory_field_without_position_is_invalid(configuration):
    form = RegistrationConfigForm(data=positions("member__name"))

    with translation.override("en"):
        assert not form.is_valid()
        errors = form.non_field_errors()

    assert len(errors) == 1
    for verbose_name in ("start", "payment interval", "membership fee"):
        assert verbose_name in errors[0]


@pytest.mark.django_db
def test_duplicate_positions_are_reported(configuration):
    data = positions("member__name", *MANDATORY_FIELDS)
    data["member__email__position"] = data["member__name__position"]
    form = RegistrationConfigForm(data=data)

    with translation.override("en"):
        assert not form.is_valid()
        assert form.non_field_errors() == ["Every position must be unique!"]


@pytest.mark.django_db
def test_save_persists_mandatory_fields(configuration):
    form = RegistrationConfigForm(data=positions(*DEFAULT_FIELDS))

    assert form.is_valid(), form.errors
    form.save()

    saved = {
        entry["name"]: entry for entry in Configuration.get_solo().registration_form
    }
    assert set(saved) == set(DEFAULT_FIELDS)
    for key in MANDATORY_FIELDS:
        assert saved[key]["position"] == DEFAULT_FIELDS.index(key) + 1


@pytest.mark.django_db
def test_create_member_form_tolerates_entry_without_position(configuration):
    configuration.registration_form = [
        {"name": "member__name", "position": 1},
        {"name": "membership__start", "default_date": DefaultDates.TODAY},
    ]
    configuration.save()

    form = CreateMemberForm()

    assert form.fields["membership__start"].initial == now().date()


@pytest.mark.django_db
def test_create_member_form_adds_missing_mandatory_fields(configuration):
    configuration.registration_form = [{"name": "member__name", "position": 1}]
    configuration.save()

    form = CreateMemberForm()

    # without the contact type in the form, members are persons
    assert (
        list(form.fields)
        == [
            "member__given_name",
            "member__family_name",
            "member__direct_address_name",
            "member__order_name",
        ]
        + MANDATORY_FIELDS
    )


@pytest.mark.django_db
def test_create_member_form_saves_membership_without_configured_fields(
    configuration,
):
    configuration.registration_form = [{"name": "member__name", "position": 1}]
    configuration.save()

    form = CreateMemberForm(
        data={
            "member__given_name": "Torsten",
            "member__family_name": "Est",
            "member__direct_address_name": "Torsten",
            "member__order_name": "Est",
            "membership__start": "2026-09-01",
            "membership__interval": FeeIntervals.MONTHLY,
            "membership__amount": "10",
        }
    )

    assert form.is_valid(), form.errors
    form.save()

    membership = Membership.objects.get(member__name="Torsten Est")
    assert str(membership.start) == "2026-09-01"
    assert membership.interval == FeeIntervals.MONTHLY
    assert membership.amount == Decimal("10")


@pytest.mark.django_db
def test_create_member_form_stays_empty_without_config(configuration):
    configuration.registration_form = None
    configuration.save()

    assert CreateMemberForm().fields == {}


def create_form_data(**fields):
    data = {
        "membership__start": "2026-09-01",
        "membership__interval": FeeIntervals.MONTHLY,
        "membership__amount": "10",
    }
    data.update({f"member__{key}": value for key, value in fields.items()})
    return data


@pytest.fixture
def form_with_contact_type(configuration):
    configuration.registration_form = [
        {"name": "member__member_contact_type", "position": 1},
        {"name": "member__name", "position": 2},
    ]
    configuration.save()


@pytest.mark.django_db
def test_new_config_preselects_the_contact_type_before_the_name(configuration):
    form = RegistrationConfigForm()

    keys = list(form.fields_extra)
    assert keys.index("member__member_contact_type") + 1 == keys.index("member__name")
    assert form.fields["member__member_contact_type__position"].initial == 2
    # removable like before: the mandatory fields are still the same three
    assert not form.fields_extra["member__member_contact_type"][2]
    assert get_mandatory_fields() == MANDATORY_FIELDS


@pytest.mark.django_db
def test_name_stays_one_group_in_the_configurator(configuration):
    form = RegistrationConfigForm()

    assert "member__name" in form.fields_extra
    for key in (
        "member__given_name",
        "member__family_name",
        "member__organization_name",
        "member__role_name",
        "member__legacy_name",
    ):
        assert key not in form.fields_extra
    # the computed name has no default value of its own
    assert "member__name__default" not in form.fields


@pytest.mark.django_db
def test_saved_config_keeps_its_positions_and_gets_no_contact_type(configuration):
    configuration.registration_form = [
        {"name": "member__email", "position": 1},
        {"name": "member__name", "position": 2},
        *({"name": key, "position": i + 3} for i, key in enumerate(MANDATORY_FIELDS)),
    ]
    configuration.save()

    form = RegistrationConfigForm()

    assert list(form.fields_extra)[:2] == ["member__email", "member__name"]
    assert form.fields["member__member_contact_type__position"].initial is None


@pytest.mark.django_db
def test_create_form_offers_the_name_fields_of_every_contact_type(
    form_with_contact_type,
):
    form = CreateMemberForm()

    assert list(form.fields)[:7] == [
        "member__member_contact_type",
        "member__given_name",
        "member__family_name",
        "member__organization_name",
        "member__role_name",
        "member__direct_address_name",
        "member__order_name",
    ]
    assert "member__name" not in form.fields
    assert "member__legacy_name" not in form.fields
    assert form.fields["member__member_contact_type"].initial == "person"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "fields,expected",
    (
        (
            {"member_contact_type": "person", "given_name": "Kim", "family_name": ""},
            "Kim",
        ),
        (
            {
                "member_contact_type": "organization",
                "organization_name": " Förderverein e.V. ",
                "given_name": "",
            },
            "Förderverein e.V.",
        ),
        (
            {"member_contact_type": "role", "role_name": "Schatzmeister"},
            "Schatzmeister",
        ),
        ({"member_contact_type": "person"}, None),
    ),
)
def test_create_form_saves_the_name_of_the_contact_type(
    form_with_contact_type, fields, expected
):
    form = CreateMemberForm(data=create_form_data(**fields))

    assert form.is_valid(), form.errors
    form.save()

    assert form.instance.name == expected
    assert form.instance.legacy_name is None


@pytest.mark.django_db
def test_create_form_refuses_names_of_another_contact_type(form_with_contact_type):
    """Without JavaScript all name fields are visible."""
    form = CreateMemberForm(
        data=create_form_data(
            member_contact_type="organization",
            organization_name="Foo e.V.",
            given_name="Anna",
        )
    )

    assert not form.is_valid()
    assert list(form.errors) == ["member__given_name"]


@pytest.mark.django_db
@pytest.mark.parametrize("length,valid", ((49, True), (50, False)))
def test_create_form_limits_the_full_name(form_with_contact_type, length, valid):
    form = CreateMemberForm(
        data=create_form_data(
            member_contact_type="person", given_name="A" * length, family_name="B" * 50
        )
    )

    assert form.is_valid() == valid
    if not valid:
        assert list(form.errors) == ["member__family_name"]
