import json

import pytest
from django.core import serializers
from django.db import connection
from django.test.utils import CaptureQueriesContext

from byro.members.models import Member, MemberContactTypes, get_member_data

PERSON = MemberContactTypes.PERSON
ORGANIZATION = MemberContactTypes.ORGANIZATION
ROLE = MemberContactTypes.ROLE


def stored_name(member):
    return Member.all_objects.values_list("name", flat=True).get(pk=member.pk)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "contact_type,fields,expected",
    (
        (
            PERSON,
            {"given_name": "Jan", "family_name": "van der Meer"},
            "Jan van der Meer",
        ),
        (
            PERSON,
            {"given_name": "Anna Maria", "family_name": "Ünal-Çelik"},
            "Anna Maria Ünal-Çelik",
        ),
        (PERSON, {"family_name": "Cher"}, "Cher"),
        (PERSON, {"given_name": "Kim", "family_name": "  "}, "Kim"),
        (PERSON, {"given_name": " Kim "}, "Kim"),
        (
            ORGANIZATION,
            {"organization_name": "Förderverein e.V."},
            "Förderverein e.V.",
        ),
        (ROLE, {"role_name": "Schatzmeister"}, "Schatzmeister"),
        # only the fields of the contact type count
        (
            ORGANIZATION,
            {"organization_name": "Foo e.V.", "given_name": "X"},
            "Foo e.V.",
        ),
        (PERSON, {"role_name": "Schatzmeister"}, None),
        # the previous name is the fallback for every contact type
        (PERSON, {"legacy_name": "Jan van der Meer"}, "Jan van der Meer"),
        (
            ORGANIZATION,
            {"legacy_name": "Foo e.V.", "organization_name": " "},
            "Foo e.V.",
        ),
        (ROLE, {"legacy_name": "Kassenwart", "role_name": ""}, "Kassenwart"),
        (
            ROLE,
            {"legacy_name": "Kassenwart", "role_name": "Schatzmeister"},
            "Schatzmeister",
        ),
        (PERSON, {}, None),
        (PERSON, {"legacy_name": ""}, ""),
        (PERSON, {"legacy_name": "  "}, "  "),
    ),
)
def test_name_is_computed_from_the_fields_of_the_contact_type(
    contact_type, fields, expected
):
    member = Member.objects.create(member_contact_type=contact_type, **fields)

    assert member.name == expected
    assert stored_name(member) == expected
    # the Python counterpart used before saving agrees with the database
    assert (
        Member.compose_name(contact_type, fields, fields.get("legacy_name")) == expected
    )


@pytest.mark.django_db
def test_setting_the_name_is_refused():
    with pytest.raises(TypeError, match="computed"):
        Member(name="Jona Than")
    with pytest.raises(TypeError, match="computed"):
        Member.objects.create(name="Jona Than")

    assert not Member.all_objects.exists()


@pytest.mark.django_db
def test_update_or_create_with_a_name_is_refused(member):
    """The import command of the byro-shackspace plugin wrote names like this."""
    with pytest.raises(TypeError, match="computed"):
        Member.objects.update_or_create(
            number="99", defaults={"name": "New", "email": "new@example.org"}
        )
    with pytest.raises(ValueError, match="computed"):
        Member.objects.update_or_create(
            number=member.number,
            defaults={"name": "New", "email": "new@example.org"},
        )

    assert not Member.all_objects.filter(number="99").exists()
    member.refresh_from_db()
    assert (member.name, member.email) == ("Jona Than", "joe@hacker.space")


@pytest.mark.django_db
def test_saving_the_name_field_is_refused(member):
    member.email = "changed@example.org"

    with pytest.raises(ValueError, match="computed"):
        member.save(update_fields=["email", "name"])

    member.refresh_from_db()
    assert member.email == "joe@hacker.space"


@pytest.mark.django_db
def test_name_is_current_after_save_without_an_extra_query(member):
    member.family_name = "Doe"
    with CaptureQueriesContext(connection) as queries:
        member.save()
    assert not [
        query
        for query in queries.captured_queries
        if query["sql"].lstrip().upper().startswith("SELECT")
    ]

    with CaptureQueriesContext(connection) as queries:
        assert member.name == "Jona Doe"
    assert len(queries.captured_queries) == 1
    with CaptureQueriesContext(connection) as queries:
        assert member.name == "Jona Doe"
    assert not queries.captured_queries


@pytest.mark.django_db
def test_saving_other_fields_keeps_the_loaded_name(member):
    member.email = "changed@example.org"
    member.save(update_fields=["email"])

    with CaptureQueriesContext(connection) as queries:
        assert member.name == "Jona Than"
    assert not queries.captured_queries


def test_unsaved_member_can_be_printed():
    member = Member(number="7", given_name="Anna", family_name="Müller")

    assert str(member) == "Member 7 (Anna Müller)"
    assert repr(member) == "<Member: Member 7 (Anna Müller)>"


@pytest.mark.django_db
def test_queries_on_the_name(member):
    nameless = Member.objects.create(number="2")
    kim = Member.objects.create(number="3", given_name="Kim")
    legacy = Member.objects.create(number="4", legacy_name="Jan van der Meer")
    organization = Member.objects.create(
        number="5", member_contact_type=ORGANIZATION, organization_name="Meer e.V."
    )

    assert set(Member.objects.filter(name__icontains="MEER")) == {
        legacy,
        organization,
    }
    assert set(Member.objects.filter(Member.get_query_for_search("meer"))) == {
        legacy,
        organization,
    }
    assert list(Member.objects.filter(name__isnull=True)) == [nameless]
    assert nameless in Member.objects.exclude(name="Kim")
    assert kim not in Member.objects.exclude(name="Kim")
    assert list(
        Member.objects.exclude(pk=nameless.pk)
        .order_by("name")
        .values_list("name", flat=True)
    ) == ["Jan van der Meer", "Jona Than", "Kim", "Meer e.V."]
    assert Member.objects.values("name").get(pk=kim.pk) == {"name": "Kim"}
    # the default ordering uses the name as well
    assert set(Member.objects.all()) == {member, nameless, kim, legacy, organization}


@pytest.mark.django_db
def test_member_fields_offer_the_name_parts_but_not_the_previous_name(member):
    fields = Member.get_fields()

    assert "member__legacy_name" not in fields
    for key in (
        "member__given_name",
        "member__family_name",
        "member__organization_name",
        "member__role_name",
    ):
        assert not fields[key].read_only
    name = fields["member__name"]
    assert name.computed
    assert name.read_only
    assert name.getter(member) == "Jona Than"
    with pytest.raises(NotImplementedError):
        name.setter(member, "Fnord")


@pytest.mark.django_db
def test_dump_and_load_leave_out_the_computed_name(member):
    data = serializers.serialize("json", [member])
    fields = json.loads(data)[0]["fields"]

    assert "name" not in fields
    assert (fields["given_name"], fields["family_name"]) == ("Jona", "Than")

    Member.all_objects.filter(pk=member.pk).update(given_name="Changed")
    for deserialized in serializers.deserialize("json", data):
        deserialized.save()

    assert stored_name(member) == "Jona Than"


@pytest.mark.django_db
def test_data_disclosure_has_no_line_for_the_previous_name():
    member = Member.objects.create(number="9", legacy_name="Alte Schreibweise")

    data = {str(label): value for label, value in get_member_data(member)}

    assert data["Name"] == "Alte Schreibweise"
    assert "Alte Schreibweise" not in [
        value for label, value in data.items() if label != "Name"
    ]


@pytest.mark.django_db
def test_old_consent_shares_the_computed_name_and_nothing_new(member):
    from byro.public.forms import PrivacyConsentForm

    legacy = Member.objects.create(number="9", legacy_name="Alte Schreibweise")
    for record in (member, legacy):
        profile = record.profile_memberpage
        profile.is_visible_to_members = True
        profile.publication_consent = {
            "fields": {"member__name": {"visibility": "share"}}
        }
        profile.save()

    assert [
        (str(entry["label"]), entry["value"])
        for entry in member.profile_memberpage.get_public_data()
    ] == [("Name", "Jona Than")]
    assert [
        entry["value"] for entry in legacy.profile_memberpage.get_public_data()
    ] == ["Alte Schreibweise"]

    form = PrivacyConsentForm(member=member)
    assert "member__legacy_name" not in form.fields
    assert form.fields["member__name"].initial == "share"
    for key in (
        "member__given_name",
        "member__family_name",
        "member__organization_name",
        "member__role_name",
    ):
        assert not form.fields[key].initial
