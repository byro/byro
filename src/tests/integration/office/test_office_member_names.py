"""Name fields in the office: the data form, the takeover of a previous name
with preview, the list filter, the hint about sort and address names, and
change proposals for the computed name."""

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from byro.common.models import LogEntry
from byro.members.models import Member, MemberContactTypes
from byro.public.models import MemberChangeProposal

pytestmark = pytest.mark.usefixtures("configuration")

ORGANIZATION = MemberContactTypes.ORGANIZATION


def data_url(member):
    return reverse("office:members.data", kwargs={"pk": member.pk})


def name_url(member):
    return reverse("office:members.name", kwargs={"pk": member.pk})


def page_data(client, member):
    """The data page as a browser submits it without changes."""
    response = client.get(data_url(member))
    data = {}
    for form in response.context["forms"]:
        for bound in form:
            value = bound.field.prepare_value(bound.value())
            if isinstance(value, bool):
                if value:
                    data[bound.html_name] = "on"
            else:
                data[bound.html_name] = "" if value is None else str(value)
    return data


def messages_of(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def stored(member):
    return Member.all_objects.values(
        "name",
        "legacy_name",
        "member_contact_type",
        "given_name",
        "family_name",
        "organization_name",
        "email",
    ).get(pk=member.pk)


def convert(member, **parts):
    for field, value in member.name_changes(parts, allow_rename=True).items():
        setattr(member, field, value)
    member.save()


@pytest.fixture
def anna():
    return Member.objects.create(
        number="10", legacy_name="Anna Müller", email="anna@example.org"
    )


# -- data form ----------------------------------------------------------------


@pytest.mark.django_db
def test_data_form_of_a_previous_name_has_no_name_fields(logged_in_client, anna):
    response = logged_in_client.get(data_url(anna))

    names = {bound.html_name for bound in response.context["forms"][0]}
    assert "Member_-given_name" not in names
    assert "Member_-legacy_name" not in names
    assert "Member_-name" not in names
    assert name_url(anna).encode() in response.content
    assert b"Anna M\xc3\xbcller" in response.content


@pytest.mark.django_db
def test_data_form_changes_a_converted_name(logged_in_client, member):
    data = page_data(logged_in_client, member)
    data["Member_-family_name"] = "Doe"

    response = logged_in_client.post(data_url(member), data)

    assert response.status_code == 302
    assert stored(member)["name"] == "Jona Doe"


@pytest.mark.django_db
def test_email_change_leaves_the_name_fields_alone(logged_in_client, member):
    member.order_name = "Than"
    member.save()
    data = page_data(logged_in_client, member)
    data["Member_-email"] = "new@example.org"

    response = logged_in_client.post(data_url(member), data)

    row = stored(member)
    assert (row["email"], row["name"], row["given_name"]) == (
        "new@example.org",
        "Jona Than",
        "Jona",
    )
    assert not [m for m in messages_of(response) if "sort name" in m]


@pytest.mark.django_db
def test_email_change_leaves_a_previous_name_alone(logged_in_client, anna):
    data = page_data(logged_in_client, anna)
    data["Member_-email"] = "new@example.org"

    response = logged_in_client.post(data_url(anna), data)

    assert response.status_code == 302
    row = stored(anna)
    assert (row["email"], row["name"], row["legacy_name"], row["given_name"]) == (
        "new@example.org",
        "Anna Müller",
        "Anna Müller",
        None,
    )


@pytest.mark.django_db
@pytest.mark.parametrize("length,valid", ((49, True), (50, False)))
def test_data_form_limits_the_full_name(logged_in_client, member, length, valid):
    data = page_data(logged_in_client, member)
    data["Member_-given_name"] = "A" * length
    data["Member_-family_name"] = "B" * 50

    response = logged_in_client.post(data_url(member), data)

    assert response.status_code == (302 if valid else 200)
    assert len(stored(member)["name"]) == (100 if valid else len("Jona Than"))


@pytest.mark.django_db
def test_type_change_in_the_data_form_may_not_remove_the_name(logged_in_client, member):
    data = page_data(logged_in_client, member)
    data["Member_-member_contact_type"] = ORGANIZATION

    response = logged_in_client.post(data_url(member), data)

    assert response.status_code == 200
    assert "Member_-organization_name" in str(response.content)
    assert stored(member)["member_contact_type"] == "person"
    assert stored(member)["name"] == "Jona Than"


@pytest.mark.django_db
def test_type_change_in_the_data_form_clears_the_person_fields(
    logged_in_client, member
):
    data = page_data(logged_in_client, member)
    data["Member_-member_contact_type"] = ORGANIZATION
    data["Member_-organization_name"] = "Than GmbH"

    logged_in_client.post(data_url(member), data)

    row = stored(member)
    assert (row["name"], row["given_name"], row["family_name"]) == (
        "Than GmbH",
        None,
        None,
    )


@pytest.mark.django_db
def test_data_form_can_remove_the_name(logged_in_client, member):
    data = page_data(logged_in_client, member)
    data["Member_-given_name"] = ""
    data["Member_-family_name"] = ""

    logged_in_client.post(data_url(member), data)

    assert stored(member)["name"] is None


@pytest.mark.django_db
def test_stale_data_form_keeps_a_name_converted_in_the_office(logged_in_client, anna):
    data = page_data(logged_in_client, anna)
    assert "Member_-given_name" not in data
    convert(anna, given_name="Anna", family_name="Müller")
    data["Member_-email"] = "new@example.org"

    response = logged_in_client.post(data_url(anna), data)

    assert response.status_code == 302
    row = stored(anna)
    assert (
        row["email"],
        row["given_name"],
        row["family_name"],
        row["legacy_name"],
    ) == (
        "new@example.org",
        "Anna",
        "Müller",
        None,
    )


@pytest.mark.django_db
def test_stale_data_form_keeps_a_name_converted_by_the_api(
    logged_in_client, create_user, anna
):
    data = page_data(logged_in_client, anna)
    api = APIClient()
    token = Token.objects.create(user=create_user("api_user", is_staff=True))
    api.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    response = api.patch(
        reverse("api:members-detail", kwargs={"pk": anna.pk}),
        {"given_name": "Anna", "family_name": "Müller"},
        format="json",
    )
    assert response.status_code == 200
    data["Member_-email"] = "new@example.org"

    logged_in_client.post(data_url(anna), data)

    row = stored(anna)
    assert (row["email"], row["name"], row["legacy_name"]) == (
        "new@example.org",
        "Anna Müller",
        None,
    )


@pytest.mark.django_db
def test_stale_data_form_with_a_type_change_never_removes_the_name(
    logged_in_client, anna
):
    data = page_data(logged_in_client, anna)
    convert(anna, given_name="Anna", family_name="Müller")
    data["Member_-member_contact_type"] = ORGANIZATION

    response = logged_in_client.post(data_url(anna), data)

    assert response.status_code == 200
    row = stored(anna)
    assert (row["member_contact_type"], row["name"]) == ("person", "Anna Müller")


@pytest.mark.django_db
def test_name_change_asks_to_check_sort_and_address_names(logged_in_client, member):
    member.order_name = "Than"
    member.direct_address_name = "Jona"
    member.save()
    data = page_data(logged_in_client, member)
    data["Member_-family_name"] = "Doe"

    response = logged_in_client.post(data_url(member), data)

    assert any("sort name" in m for m in messages_of(response))
    # manual values are kept
    member.refresh_from_db()
    assert (member.order_name, member.direct_address_name) == ("Than", "Jona")


# -- takeover with preview ----------------------------------------------------


def takeover_data(member, **fields):
    data = {
        "member_contact_type": member.member_contact_type,
        "previous_name": member.legacy_name,
        "previous_contact_type": member.member_contact_type,
    }
    data.update(fields)
    return data


@pytest.mark.django_db
def test_takeover_page_shows_the_previous_name(logged_in_client, anna):
    response = logged_in_client.get(name_url(anna))

    assert response.status_code == 200
    assert b"Anna M\xc3\xbcller" in response.content
    assert response.context["form"]["previous_name"].value() == "Anna Müller"


@pytest.mark.django_db
def test_preview_changes_nothing_and_confirm_takes_over(logged_in_client, anna):
    data = takeover_data(anna, given_name="Anna", family_name="Mueller")

    response = logged_in_client.post(name_url(anna), {**data, "preview": "1"})

    assert response.status_code == 200
    assert response.context["form"].new_name == "Anna Mueller"
    assert stored(anna)["legacy_name"] == "Anna Müller"

    response = logged_in_client.post(name_url(anna), {**data, "confirm": "1"})

    assert response.status_code == 302
    assert response["Location"] == data_url(anna)
    row = stored(anna)
    assert (row["name"], row["legacy_name"]) == ("Anna Mueller", None)
    entry = LogEntry.objects.filter(action_type="byro.members.updated").last()
    assert "Anna" not in str(entry.data)


@pytest.mark.django_db
def test_cancelled_takeover_changes_nothing(logged_in_client, anna):
    before = stored(anna)
    data = takeover_data(anna, given_name="Anna", family_name="Mueller")
    logged_in_client.post(name_url(anna), {**data, "preview": "1"})

    response = logged_in_client.get(data_url(anna))

    assert response.status_code == 200
    assert stored(anna) == before


@pytest.mark.django_db
def test_takeover_without_a_name_is_refused(logged_in_client, anna):
    data = takeover_data(anna, given_name="", family_name="")

    response = logged_in_client.post(name_url(anna), {**data, "confirm": "1"})

    assert response.status_code == 200
    assert response.context["form"].errors
    assert stored(anna)["legacy_name"] == "Anna Müller"


@pytest.mark.django_db
def test_stale_preview_after_a_name_change_saves_nothing(logged_in_client, anna):
    data = takeover_data(anna, given_name="Anna", family_name="Mueller")
    Member.objects.filter(pk=anna.pk).update(legacy_name="Anna Müller-Lüdenscheidt")

    response = logged_in_client.post(name_url(anna), {**data, "confirm": "1"})

    assert response.status_code == 200
    assert any("changed in the meantime" in m for m in messages_of(response))
    assert stored(anna)["legacy_name"] == "Anna Müller-Lüdenscheidt"


@pytest.mark.django_db
def test_stale_preview_after_a_type_change_saves_nothing(logged_in_client):
    club = Member.objects.create(number="11", legacy_name="Foo e.V.")
    data = takeover_data(club, given_name="Foo", family_name="e.V.")
    Member.objects.filter(pk=club.pk).update(member_contact_type=ORGANIZATION)

    response = logged_in_client.post(name_url(club), {**data, "confirm": "1"})

    assert response.status_code == 200
    assert any("changed in the meantime" in m for m in messages_of(response))
    row = stored(club)
    assert (row["legacy_name"], row["member_contact_type"], row["given_name"]) == (
        "Foo e.V.",
        ORGANIZATION,
        None,
    )


@pytest.mark.django_db
def test_unchanged_record_is_taken_over_with_a_new_contact_type(logged_in_client):
    club = Member.objects.create(number="11", legacy_name="Foo e.V.")
    data = takeover_data(
        club, member_contact_type=ORGANIZATION, organization_name="Foo e.V."
    )

    response = logged_in_client.post(name_url(club), {**data, "confirm": "1"})

    assert response.status_code == 302
    row = stored(club)
    assert (row["name"], row["legacy_name"], row["member_contact_type"]) == (
        "Foo e.V.",
        None,
        ORGANIZATION,
    )


@pytest.mark.django_db
def test_takeover_page_of_a_converted_member_redirects(logged_in_client, member):
    response = logged_in_client.get(name_url(member))

    assert response.status_code == 302
    assert response["Location"] == data_url(member)


@pytest.mark.django_db
def test_takeover_page_needs_backend_access(client, login_user, create_user, anna):
    response = client.get(name_url(anna))
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("common:login"))

    login_user(client, create_user("no_backend"))
    response = client.post(
        name_url(anna),
        {
            **takeover_data(anna, given_name="Anna", family_name="Müller"),
            "confirm": "1",
        },
    )
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("common:login"))
    assert stored(anna)["legacy_name"] == "Anna Müller"


# -- list filter ----------------------------------------------------------------


@pytest.mark.django_db
def test_list_filter_for_names_not_converted_yet(logged_in_client, member, anna):
    Member.objects.create(number="12", legacy_name="  ")

    response = logged_in_client.get(
        reverse("office:members.list"), {"filter": "legacy_name"}
    )

    assert [m.pk for m in response.context["members"]] == [anna.pk]
    assert b'value="legacy_name"' in response.content


# -- change proposals for the computed name --------------------------------------


@pytest.fixture
def name_proposal(member):
    return MemberChangeProposal.objects.create(
        member=member, field_id="member__name", new_value="Jona Thanner"
    )


def proposal_action(client, member, proposal, action, value=None):
    value = proposal.new_value if value is None else value
    return client.post(
        data_url(member),
        {f"{action}_{proposal.pk}": "1", f"value_{proposal.pk}": value},
    )


@pytest.mark.django_db
def test_name_proposal_cannot_be_applied_automatically(
    logged_in_client, member, name_proposal
):
    response = proposal_action(logged_in_client, member, name_proposal, "accept")

    assert any("cannot be applied automatically" in m for m in messages_of(response))
    assert stored(member)["name"] == "Jona Than"
    assert member.change_proposals.count() == 1
    page = logged_in_client.get(data_url(member)).content
    assert f'name="accept_{name_proposal.pk}"'.encode() not in page
    assert f'name="done_{name_proposal.pk}"'.encode() in page


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action,log_action",
    (
        ("done", "byro.members.data.proposal.completed"),
        ("reject", "byro.members.data.proposal.rejected"),
    ),
)
def test_closing_a_name_proposal_logs_no_name(
    logged_in_client, member, name_proposal, action, log_action
):
    proposal_action(logged_in_client, member, name_proposal, action)

    assert member.change_proposals.count() == 0
    entry = LogEntry.objects.get(action_type=log_action)
    assert entry.data["field"] == "member__name"
    assert "value" not in entry.data
    assert "Jona" not in str(entry.data)


@pytest.mark.django_db
@pytest.mark.parametrize("action", ("done", "reject"))
def test_changed_name_proposal_stays_open(
    logged_in_client, member, name_proposal, action
):
    shown = name_proposal.new_value
    # the member changes the proposal after the office opened the page
    name_proposal.new_value = "Jona Thannhäuser"
    name_proposal.save()

    response = proposal_action(logged_in_client, member, name_proposal, action, shown)

    assert any("changed in the meantime" in m for m in messages_of(response))
    assert member.change_proposals.get().new_value == "Jona Thannhäuser"
    assert not LogEntry.objects.filter(
        action_type__startswith="byro.members.data.proposal"
    ).exists()


@pytest.mark.django_db
def test_add_page_offers_every_name_field_without_javascript(
    logged_in_client, configuration
):
    """Only the script hides the fields of the other contact types."""
    configuration.registration_form = [
        {"name": "member__member_contact_type", "position": 1},
        {"name": "member__name", "position": 2},
    ]
    configuration.save()

    content = logged_in_client.get(reverse("office:members.add")).content.decode()

    for field in ("given_name", "family_name", "organization_name", "role_name"):
        tag = content[content.index(f'name="member__{field}"') :].split(">")[0]
        assert "disabled" not in tag
        assert "hidden" not in tag
    assert 'name="member__name"' not in content
