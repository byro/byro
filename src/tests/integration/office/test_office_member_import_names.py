"""Name columns in the CSV import: the parts are imported row by row through
the same rule as everywhere else, "Name" is computed and only compared."""

import pytest
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import translation

from byro.members.models import Member, MemberContactTypes

pytestmark = pytest.mark.usefixtures("configuration")

DEFAULT_CSV = "byro.office.members.import.default_csv"
GERMAN_CSV = "byro.office.members.import.default_csv_german"


def labels(*field_ids):
    fields = Member.get_fields()
    return [str(fields[field_id].name) for field_id in field_ids]


def import_csv(client, rows, importer=DEFAULT_CSV, delimiter=","):
    # With a byte order mark like byro's own export: the encoding detection
    # cannot tell UTF-8 from Latin-1 in a short file without one.
    body = "\ufeff" + "".join(delimiter.join(row) + "\r\n" for row in rows)
    response = client.post(
        reverse("office:members.list.import"),
        {
            "importer": importer,
            "upload_file": SimpleUploadedFile(
                "members.csv", body.encode(), content_type="text/csv"
            ),
        },
    )
    return response, [str(message) for message in get_messages(response.wsgi_request)]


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


@pytest.fixture
def anna():
    return Member.objects.create(number="10", legacy_name="Anna Müller")


@pytest.fixture
def kim():
    return Member.objects.create(number="11", legacy_name="Kim")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "order", ((0, 1, 2), (2, 1, 0), (1, 0, 2)), ids=("id-first", "id-last", "mixed")
)
def test_identical_takeover_in_any_column_order(logged_in_client, anna, order):
    header = labels("_internal_id", "member__given_name", "member__family_name")
    row = [str(anna.pk), "Anna", "Müller"]

    response, messages = import_csv(
        logged_in_client,
        [[header[i] for i in order], [row[i] for i in order]],
    )

    assert messages == []
    assert response["Location"] == reverse("office:members.list")
    assert stored(anna)["legacy_name"] is None
    assert (stored(anna)["given_name"], stored(anna)["family_name"]) == (
        "Anna",
        "Müller",
    )


@pytest.mark.django_db
def test_takeover_with_german_headers_and_semicolons(
    logged_in_client, anna, kim, settings
):
    settings.DEFAULT_LANGUAGE = "de"
    with translation.override("de"):
        header = labels("member__family_name", "_internal_id", "member__given_name")

    response, messages = import_csv(
        logged_in_client,
        [header, ["Müller", str(anna.pk), "Anna"], ["", str(kim.pk), "Kim"]],
        importer=GERMAN_CSV,
        delimiter=";",
    )

    assert messages == []
    assert (stored(anna)["name"], stored(anna)["legacy_name"]) == ("Anna Müller", None)
    assert (stored(kim)["name"], stored(kim)["legacy_name"]) == ("Kim", None)


@pytest.mark.django_db
def test_rows_without_parts_keep_the_previous_name(logged_in_client, anna):
    club = Member.objects.create(
        number="12",
        member_contact_type=MemberContactTypes.ORGANIZATION,
        legacy_name="Foo e.V.",
    )
    header = labels(
        "_internal_id",
        "member__given_name",
        "member__family_name",
        "member__organization_name",
        "member__email",
    )

    response, messages = import_csv(
        logged_in_client,
        [
            header,
            [str(anna.pk), "", "", "", "anna@example.org"],
            [str(club.pk), "", "", "", "club@example.org"],
        ],
    )

    assert messages == []
    assert stored(anna)["email"] == "anna@example.org"
    assert stored(anna)["legacy_name"] == "Anna Müller"
    assert (stored(club)["name"], stored(club)["legacy_name"]) == (
        "Foo e.V.",
        "Foo e.V.",
    )


@pytest.mark.django_db
def test_error_in_the_second_row_rolls_back_the_first(logged_in_client, anna, kim):
    header = labels("_internal_id", "member__given_name", "member__family_name")

    response, messages = import_csv(
        logged_in_client,
        [header, [str(kim.pk), "Kim", ""], [str(anna.pk), "Anna", ""]],
    )

    assert response["Location"] == reverse("office:members.list.import")
    assert len(messages) == 1
    assert messages[0].startswith(f'Row 3, column "{header[1]}": ')
    assert "differs from the previous name" in messages[0]
    # the first row was fine, but nothing of the import is kept
    assert stored(kim)["legacy_name"] == "Kim"
    assert stored(anna)["legacy_name"] == "Anna Müller"


@pytest.mark.django_db
def test_takeover_needs_every_name_column(logged_in_client, anna):
    header = labels("_internal_id", "member__given_name")

    response, messages = import_csv(
        logged_in_client, [header, [str(anna.pk), "Anna Müller"]]
    )

    family_name = labels("member__family_name")[0]
    assert messages == [
        f'Row 2, column "{family_name}": To replace the previous name, submit this '
        "field as well (it may be empty)."
    ]
    assert stored(anna)["legacy_name"] == "Anna Müller"


@pytest.mark.django_db
def test_changed_name_column_is_refused(logged_in_client, member):
    header = labels("_internal_id", "member__name", "member__email")

    response, messages = import_csv(
        logged_in_client,
        [header, [str(member.pk), "Jona Renamed", "new@example.org"]],
    )

    assert messages == [
        f'Row 2, column "{header[1]}": The name is computed from the name fields '
        "and cannot be changed in this column."
    ]
    assert (stored(member)["name"], stored(member)["email"]) == (
        "Jona Than",
        "joe@hacker.space",
    )


@pytest.mark.django_db
def test_name_column_for_a_new_member_is_refused(logged_in_client):
    response, messages = import_csv(
        logged_in_client, [labels("member__name"), ["Jane Doe"]]
    )

    assert len(messages) == 1
    assert messages[0].startswith('Row 2, column "Name": ')
    assert not Member.objects.exists()


@pytest.mark.django_db
def test_unchanged_name_column_is_ignored(logged_in_client, member, anna):
    header = labels("_internal_id", "member__name", "member__email")

    response, messages = import_csv(
        logged_in_client,
        [
            header,
            [str(member.pk), "Jona Than", "new@example.org"],
            [str(anna.pk), "Anna Müller", "anna@example.org"],
        ],
    )

    assert messages == []
    assert stored(member)["email"] == "new@example.org"
    assert stored(anna)["email"] == "anna@example.org"


@pytest.mark.django_db
def test_stale_export_cannot_remove_a_converted_name(logged_in_client, anna):
    export = logged_in_client.post(
        reverse("office:members.list.export"),
        {
            "field_list": [
                "_internal_id",
                "member__name",
                "member__given_name",
                "member__family_name",
            ],
            "member_filter": "all",
            "export_format": "csv",
        },
    )
    body = b"".join(export.streaming_content)
    # converted in the office after the export
    changes = anna.name_changes({"given_name": "Anna", "family_name": "Müller"})
    for field, value in changes.items():
        setattr(anna, field, value)
    anna.save()

    response = logged_in_client.post(
        reverse("office:members.list.import"),
        {
            "importer": DEFAULT_CSV,
            "upload_file": SimpleUploadedFile(
                "members.csv", body, content_type="text/csv"
            ),
        },
    )

    messages = [str(message) for message in get_messages(response.wsgi_request)]
    assert len(messages) == 1
    assert "cannot be removed" in messages[0]
    assert (stored(anna)["given_name"], stored(anna)["family_name"]) == (
        "Anna",
        "Müller",
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "organization_name,expected",
    (("Than GmbH", "Than GmbH"), ("", "Jona Than")),
)
def test_type_change_by_csv(logged_in_client, member, organization_name, expected):
    header = labels(
        "_internal_id", "member__member_contact_type", "member__organization_name"
    )

    response, messages = import_csv(
        logged_in_client,
        [header, [str(member.pk), "organization", organization_name]],
    )

    assert stored(member)["name"] == expected
    if organization_name:
        assert messages == []
        assert stored(member)["given_name"] is None
    else:
        assert len(messages) == 1
        assert "would remove the name" in messages[0]


@pytest.mark.django_db
def test_unknown_contact_type_is_refused(logged_in_client, member):
    header = labels("_internal_id", "member__member_contact_type")

    response, messages = import_csv(
        logged_in_client, [header, [str(member.pk), "club"]]
    )

    assert messages == [f'Row 2, column "{header[1]}": Unknown contact type.']
    assert stored(member)["member_contact_type"] == MemberContactTypes.PERSON


@pytest.mark.django_db
def test_export_filter_for_names_not_converted_yet(logged_in_client, member, anna):
    Member.objects.create(number="13", legacy_name="  ")

    response = logged_in_client.post(
        reverse("office:members.list.export"),
        {
            "field_list": ["member__number"],
            "member_filter": "legacy_name",
            "export_format": "csv",
        },
    )

    rows = b"".join(response.streaming_content).decode("utf-8-sig").splitlines()
    assert rows[1:] == ["10"]


@pytest.mark.django_db
@pytest.mark.parametrize("length,valid", ((49, True), (50, False)))
def test_import_limits_the_full_name(logged_in_client, member, length, valid):
    header = labels("_internal_id", "member__given_name", "member__family_name")

    response, messages = import_csv(
        logged_in_client, [header, [str(member.pk), "A" * length, "B" * 50]]
    )

    if valid:
        assert messages == []
        assert len(stored(member)["name"]) == 100
    else:
        assert len(messages) == 1
        assert messages[0].startswith(f'Row 2, column "{header[2]}": ')
        assert stored(member)["name"] == "Jona Than"
