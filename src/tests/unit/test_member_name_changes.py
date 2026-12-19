"""The rule that turns submitted name fields into a change set. Every write
path (wizard, office, API, CSV) applies the result of ``name_changes``."""

import pytest
from django.core.exceptions import ValidationError

from byro.members.models import Member, MemberContactTypes

PERSON = MemberContactTypes.PERSON
ORGANIZATION = MemberContactTypes.ORGANIZATION
ROLE = MemberContactTypes.ROLE


def legacy(name, contact_type=PERSON):
    return Member.objects.create(member_contact_type=contact_type, legacy_name=name)


def person(given_name, family_name):
    return Member.objects.create(given_name=given_name, family_name=family_name)


def apply(member, changes):
    for field, value in changes.items():
        setattr(member, field, value)
    member.save()
    member.refresh_from_db()
    return member


def error_codes(excinfo):
    return {
        field: [error.code for error in errors]
        for field, errors in excinfo.value.error_dict.items()
    }


# -- examples from the plan ---------------------------------------------------


@pytest.mark.django_db
def test_first_takeover_without_the_family_name_is_refused():
    member = legacy("Anna Müller")

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes({"given_name": "Anna", "family_name": ""})

    assert error_codes(excinfo) == {"given_name": ["differs"]}


@pytest.mark.django_db
def test_identical_first_takeover_clears_the_previous_name():
    member = legacy("Anna Müller")

    changes = member.name_changes({"given_name": "Anna", "family_name": "Müller"})

    assert changes == {
        "given_name": "Anna",
        "family_name": "Müller",
        "legacy_name": None,
    }
    member = apply(member, changes)
    assert (member.name, member.legacy_name) == ("Anna Müller", None)


@pytest.mark.django_db
@pytest.mark.parametrize("old_name", ("Kim", " Kim ", "Kim  "))
def test_single_name_is_taken_over_with_an_explicitly_empty_family_name(old_name):
    member = legacy(old_name)

    changes = member.name_changes({"given_name": "Kim", "family_name": None})

    assert apply(member, changes).name == "Kim"


@pytest.mark.django_db
def test_inner_spaces_are_compared_exactly():
    member = legacy("Anna  Müller")

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes({"given_name": "Anna", "family_name": "Müller"})

    assert error_codes(excinfo) == {"given_name": ["differs"]}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "contact_type,field",
    ((ORGANIZATION, "organization_name"), (ROLE, "role_name")),
)
def test_previous_name_stays_while_the_own_field_is_empty(contact_type, field):
    member = legacy("Kassenwart", contact_type)

    assert member.name_changes({field: ""}) == {}
    assert member.name_changes({}) == {}


@pytest.mark.django_db
def test_differing_takeover_needs_the_confirmed_preview():
    member = legacy("Anna Muller")
    submitted = {"given_name": "Anna", "family_name": "Müller"}

    with pytest.raises(ValidationError):
        member.name_changes(submitted)
    changes = member.name_changes(submitted, allow_rename=True)

    member = apply(member, changes)
    assert (member.name, member.legacy_name) == ("Anna Müller", None)


@pytest.mark.django_db
def test_type_change_may_not_remove_a_converted_name():
    member = person("Anna", "Müller")

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes({"organization_name": ""}, contact_type=ORGANIZATION)
    with pytest.raises(ValidationError):
        member.name_changes({}, contact_type=ORGANIZATION, allow_clear=True)

    assert error_codes(excinfo) == {"organization_name": ["type_change_removes_name"]}


@pytest.mark.django_db
def test_type_change_with_a_new_name_clears_the_other_fields():
    member = person("Anna", "Müller")

    changes = member.name_changes(
        {"organization_name": "Müller GmbH", "given_name": "Anna"},
        contact_type=ORGANIZATION,
    )

    assert changes == {
        "organization_name": "Müller GmbH",
        "given_name": None,
        "family_name": None,
        "member_contact_type": ORGANIZATION,
    }
    member = apply(member, changes)
    assert member.name == "Müller GmbH"
    # switching back does not bring the old name back
    member = apply(
        member,
        member.name_changes({"role_name": "Kassenwart"}, contact_type=ROLE),
    )
    member.member_contact_type = PERSON
    assert member.composed_name is None


@pytest.mark.django_db
def test_partial_update_of_a_converted_name_keeps_the_other_part():
    member = person("Anna", "Müller")

    changes = member.name_changes({"given_name": "Anne"})

    assert changes == {"given_name": "Anne"}
    assert apply(member, changes).name == "Anne Müller"


@pytest.mark.django_db
def test_removing_a_name_needs_the_office_data_form():
    member = person("Anna", "Müller")
    submitted = {"given_name": "", "family_name": None}

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes(submitted)
    changes = member.name_changes(submitted, allow_clear=True)

    assert error_codes(excinfo) == {"given_name": ["clear_not_allowed"]}
    assert apply(member, changes).name is None


# -- further rules ------------------------------------------------------------


@pytest.mark.django_db
def test_first_takeover_needs_every_field_of_the_contact_type():
    member = legacy("Anna Müller")

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes({"given_name": "Anna Müller"})

    assert error_codes(excinfo) == {"family_name": ["incomplete"]}


@pytest.mark.django_db
def test_first_takeover_into_another_contact_type():
    member = legacy("Foo e.V.")

    changes = member.name_changes(
        {"organization_name": "Foo e.V."}, contact_type=ORGANIZATION
    )

    member = apply(member, changes)
    assert (member.member_contact_type, member.name, member.legacy_name) == (
        ORGANIZATION,
        "Foo e.V.",
        None,
    )


@pytest.mark.django_db
def test_type_change_of_a_record_with_a_previous_name_keeps_it():
    member = legacy("Foo e.V.")

    changes = member.name_changes({}, contact_type=ORGANIZATION)

    assert changes == {"member_contact_type": ORGANIZATION}
    member = apply(member, changes)
    assert (member.name, member.legacy_name) == ("Foo e.V.", "Foo e.V.")


@pytest.mark.django_db
def test_values_of_another_contact_type_are_refused():
    member = person("Anna", "Müller")

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes(
            {"organization_name": "Müller GmbH", "family_name": "Meier"},
        )

    assert error_codes(excinfo) == {"organization_name": ["contradiction"]}


@pytest.mark.django_db
def test_unchanged_values_of_the_previous_type_are_no_contradiction():
    """An echoed record or a form without JavaScript still holds them."""
    member = person("Anna", "Müller")

    changes = member.name_changes(
        {
            "given_name": "Anna",
            "family_name": "Müller",
            "organization_name": "Müller GmbH",
            "role_name": "",
        },
        contact_type=ORGANIZATION,
    )

    assert changes["given_name"] is None
    assert changes["family_name"] is None


@pytest.mark.django_db
def test_unknown_contact_type_is_refused():
    member = person("Anna", "Müller")

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes({"given_name": "Anna"}, contact_type="club")

    assert error_codes(excinfo) == {"member_contact_type": ["unknown_contact_type"]}


@pytest.mark.django_db
def test_new_member_keeps_only_the_fields_of_its_type():
    member = Member(member_contact_type=ROLE)

    changes = member.name_changes({"role_name": " Schatzmeister ", "given_name": ""})

    assert changes == {"role_name": "Schatzmeister"}


@pytest.mark.django_db
def test_new_member_without_a_name_is_allowed():
    assert Member().name_changes({"given_name": "", "family_name": ""}) == {}


@pytest.mark.django_db
def test_previous_name_of_spaces_only_counts_as_empty():
    member = legacy("  ")

    changes = member.name_changes({"given_name": "Anna"})

    assert changes == {"given_name": "Anna", "legacy_name": None}
    assert apply(member, changes).name == "Anna"


@pytest.mark.django_db
def test_other_whitespace_is_stripped():
    member = Member()

    changes = member.name_changes({"given_name": "\tAnna\n", "family_name": " "})

    assert changes == {"given_name": "Anna"}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "contact_type,submitted",
    (
        (PERSON, {"given_name": "A" * 49, "family_name": "B" * 50}),
        (PERSON, {"family_name": "B" * 100}),
        (ORGANIZATION, {"organization_name": "O" * 100}),
        (ROLE, {"role_name": "R" * 100}),
    ),
)
def test_name_of_100_characters_is_allowed(contact_type, submitted):
    member = Member(member_contact_type=contact_type)

    member = apply(member, member.name_changes(submitted))

    assert len(member.name) == 100


@pytest.mark.django_db
@pytest.mark.parametrize(
    "contact_type,submitted,field",
    (
        (PERSON, {"given_name": "A" * 50, "family_name": "B" * 50}, "family_name"),
        (ORGANIZATION, {"organization_name": "O" * 101}, "organization_name"),
        (ROLE, {"role_name": "R" * 101}, "role_name"),
    ),
)
def test_name_of_101_characters_is_refused(contact_type, submitted, field):
    member = Member(member_contact_type=contact_type)

    with pytest.raises(ValidationError) as excinfo:
        member.name_changes(submitted)

    assert error_codes(excinfo) == {field: ["too_long"]}


@pytest.mark.django_db
def test_too_long_previous_name_is_compared_but_never_cut():
    member = legacy("A" * 50 + " " + "B" * 49)

    changes = member.name_changes({"given_name": "A" * 50, "family_name": "B" * 49})

    assert len(apply(member, changes).name) == 100
