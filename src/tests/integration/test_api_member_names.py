"""Name fields in the member API: the parts are written, ``name`` is computed
and the previous name stays internal."""

import pytest
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from byro.members.models import Member, MemberContactTypes, MemberTypes

PERSON = MemberContactTypes.PERSON
ORGANIZATION = MemberContactTypes.ORGANIZATION


@pytest.fixture
def api(create_user):
    token = Token.objects.create(user=create_user("api_user", is_staff=True))
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client


def detail(member):
    return reverse("api:members-detail", kwargs={"pk": member.pk})


def echo(api, member):
    """The record as read, without the nested data a PUT does not need (the
    nested member page profile cannot be sent back unchanged)."""
    data = api.get(detail(member)).json()
    return {
        key: value
        for key, value in data.items()
        if key != "memberships" and not key.startswith("profile_")
    }


def stored(member):
    return Member.all_objects.values(
        "name",
        "legacy_name",
        "member_contact_type",
        "given_name",
        "family_name",
        "organization_name",
        "role_name",
        "email",
    ).get(pk=member.pk)


@pytest.fixture
def anna():
    return Member.objects.create(
        number="10", legacy_name="Anna Müller", email="anna@example.org"
    )


@pytest.mark.django_db
def test_name_parts_are_read_and_the_previous_name_stays_internal(api, anna, member):
    data = api.get(detail(anna)).json()

    assert data["name"] == "Anna Müller"
    assert "legacy_name" not in data
    assert (data["given_name"], data["family_name"]) == (None, None)
    assert api.get(detail(member)).json()["given_name"] == "Jona"


@pytest.mark.django_db
def test_schema_has_a_nullable_name_and_no_previous_name(api):
    schema = APIClient().get(reverse("api:schema"), {"format": "json"}).json()
    properties = schema["components"]["schemas"]["Member"]["properties"]

    assert "legacy_name" not in properties
    assert properties["name"]["readOnly"]
    assert properties["name"]["nullable"]
    assert "given_name" in properties


@pytest.mark.django_db
def test_create_with_name_parts(api):
    response = api.post(
        reverse("api:members-list"),
        {
            "member_contact_type": ORGANIZATION,
            "organization_name": "Förderverein e.V.",
            "given_name": "",
        },
        format="json",
    )

    assert response.status_code == 201, response.json()
    assert response.json()["name"] == "Förderverein e.V."
    member = Member.objects.get(pk=response.json()["id"])
    assert stored(member)["legacy_name"] is None


@pytest.mark.django_db
@pytest.mark.parametrize("name", ("Jona Than", "Someone Else"))
def test_writing_the_name_on_create_is_refused(api, name):
    response = api.post(
        reverse("api:members-list"),
        {"given_name": "Jona", "family_name": "Than", "name": name},
        format="json",
    )

    assert response.status_code == 400
    assert "name" in response.json()
    assert not Member.objects.exists()


@pytest.mark.django_db
def test_unchanged_name_is_ignored_and_a_changed_one_refused(api, member):
    response = api.patch(
        detail(member), {"name": "Jona Than", "email": "new@example.org"}, format="json"
    )
    assert response.status_code == 200, response.json()
    assert stored(member)["email"] == "new@example.org"

    response = api.patch(detail(member), {"name": "Jona Renamed"}, format="json")
    assert response.status_code == 400
    assert "name" in response.json()
    assert stored(member)["name"] == "Jona Than"


@pytest.mark.django_db
@pytest.mark.parametrize("value", (None, "", "Anna Müller"))
def test_writing_the_previous_name_is_refused(api, anna, value):
    response = api.patch(detail(anna), {"legacy_name": value}, format="json")

    assert response.status_code == 400
    assert "legacy_name" in response.json()
    assert stored(anna)["legacy_name"] == "Anna Müller"


@pytest.mark.django_db
def test_get_put_round_trip_keeps_working(api, member):
    data = echo(api, member)
    data["email"] = "round@example.org"

    response = api.put(detail(member), data, format="json")

    assert response.status_code == 200, response.json()
    assert stored(member)["email"] == "round@example.org"
    assert stored(member)["name"] == "Jona Than"


@pytest.mark.django_db
def test_identical_takeover_clears_the_previous_name(api, anna):
    response = api.patch(
        detail(anna), {"given_name": "Anna", "family_name": "Müller"}, format="json"
    )

    assert response.status_code == 200, response.json()
    assert response.json()["name"] == "Anna Müller"
    assert stored(anna)["legacy_name"] is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    "payload,field",
    (
        ({"given_name": "Anna", "family_name": ""}, "given_name"),
        ({"given_name": "Anna", "family_name": None}, "given_name"),
        ({"given_name": "Anna Müller"}, "family_name"),
        ({"given_name": "Anne", "family_name": "Müller"}, "given_name"),
    ),
)
def test_takeover_that_would_change_the_name_is_refused(api, anna, payload, field):
    before = stored(anna)

    response = api.patch(detail(anna), payload, format="json")

    assert response.status_code == 400
    assert field in response.json()
    assert stored(anna) == before


@pytest.mark.django_db
def test_single_name_is_taken_over(api):
    kim = Member.objects.create(number="11", legacy_name="Kim")

    response = api.patch(
        detail(kim), {"given_name": "Kim", "family_name": None}, format="json"
    )

    assert response.status_code == 200, response.json()
    assert (stored(kim)["name"], stored(kim)["legacy_name"]) == ("Kim", None)


@pytest.mark.django_db
def test_email_change_leaves_a_previous_name_alone(api):
    club = Member.objects.create(
        number="12", member_contact_type=ORGANIZATION, legacy_name="Foo e.V."
    )

    response = api.patch(
        detail(club),
        {"email": "club@example.org", "organization_name": ""},
        format="json",
    )

    assert response.status_code == 200, response.json()
    assert (stored(club)["name"], stored(club)["legacy_name"]) == (
        "Foo e.V.",
        "Foo e.V.",
    )


@pytest.mark.django_db
def test_type_change_may_not_remove_the_name(api, member):
    before = stored(member)

    response = api.patch(
        detail(member),
        {"member_contact_type": ORGANIZATION, "organization_name": ""},
        format="json",
    )

    assert response.status_code == 400
    assert "organization_name" in response.json()
    assert stored(member) == before


@pytest.mark.django_db
def test_type_change_with_a_name_clears_the_person_fields(api, member):
    """The echoed person fields are no contradiction and are not written back."""
    data = echo(api, member)
    data.update(member_contact_type=ORGANIZATION, organization_name="Than GmbH")

    response = api.put(detail(member), data, format="json")

    assert response.status_code == 200, response.json()
    assert response.json()["name"] == "Than GmbH"
    row = stored(member)
    assert (row["given_name"], row["family_name"], row["name"]) == (
        None,
        None,
        "Than GmbH",
    )


@pytest.mark.django_db
def test_patch_of_one_part_keeps_the_other(api, member):
    response = api.patch(detail(member), {"given_name": "Jonas"}, format="json")

    assert response.status_code == 200, response.json()
    assert response.json()["name"] == "Jonas Than"


@pytest.mark.django_db
def test_removing_the_name_is_refused(api, member):
    response = api.patch(
        detail(member), {"given_name": None, "family_name": ""}, format="json"
    )

    assert response.status_code == 400
    assert stored(member)["name"] == "Jona Than"


@pytest.mark.django_db
def test_values_of_another_contact_type_are_refused(api, member):
    response = api.patch(detail(member), {"role_name": "Kassenwart"}, format="json")

    assert response.status_code == 400
    assert "role_name" in response.json()


@pytest.mark.django_db
def test_too_long_name_is_refused(api, member):
    response = api.patch(
        detail(member), {"given_name": "A" * 50, "family_name": "B" * 50}, format="json"
    )

    assert response.status_code == 400
    assert "family_name" in response.json()


@pytest.mark.django_db
def test_external_contact_is_taken_over(api):
    external = Member.all_objects.create(
        number="13", membership_type=MemberTypes.EXTERNAL, legacy_name="Kassenwart"
    )

    response = api.patch(
        detail(external),
        {"member_contact_type": "role", "role_name": "Kassenwart"},
        format="json",
    )

    assert response.status_code == 200, response.json()
    assert (stored(external)["name"], stored(external)["legacy_name"]) == (
        "Kassenwart",
        None,
    )


@pytest.mark.django_db
def test_name_filter_finds_converted_and_previous_names(api, member, anna):
    response = api.get(reverse("api:members-list"), {"name__contains": "üller"})
    ids = [row["id"] for row in response.json()["results"]]
    assert ids == [anna.pk]

    response = api.get(reverse("api:members-list"), {"name__contains": "than"})
    assert [row["id"] for row in response.json()["results"]] == [member.pk]
