"""Upgrade and rollback of the split name fields on the real schema. The test
runs the migrations inside the test database, so it covers every database
the suite runs on (SQLite, PostgreSQL and MariaDB in CI)."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader

BEFORE = ("members", "0014_alter_member_options")
MIGRATION = ("members", "0015_structured_names")

# (number, contact type, name before the update)
OLD_MEMBERS = (
    ("1", "person", "Jan van der Meer"),
    ("2", "person", "Cher"),
    ("3", "organization", "Förderverein Ünal-Çelik e.V."),
    ("4", "role", "Schatzmeister"),
    ("5", "person", None),
    ("6", "organization", ""),
    ("7", "role", "  "),
    ("8", "person", "Kim"),
)
NAME_PARTS = ("given_name", "family_name", "organization_name", "role_name")


@pytest.fixture
def migrate_schema():
    """Run the real migrations, schema changes included, and return the
    historical models of the target. The latest state is restored afterwards."""

    def run(target):
        MigrationExecutor(connection).migrate([target])
        return MigrationLoader(connection).project_state(target).apps

    yield run
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


def names(Member, field="name"):
    return dict(Member.objects.values_list("number", field))


def name_queries(Member):
    return (
        sorted(
            Member.objects.filter(name__isnull=True).values_list("number", flat=True)
        ),
        sorted(Member.objects.exclude(name="Kim").values_list("number", flat=True)),
    )


@pytest.mark.django_db(transaction=True)
def test_upgrade_keeps_every_name_and_rollback_keeps_converted_names(
    migrate_schema,
):
    OldMember = migrate_schema(BEFORE).get_model("members", "Member")
    for number, contact_type, name in OLD_MEMBERS:
        OldMember.objects.create(
            number=number, member_contact_type=contact_type, name=name
        )
    before = names(OldMember)
    queries_before = name_queries(OldMember)

    Member = migrate_schema(MIGRATION).get_model("members", "Member")

    assert names(Member) == before
    assert names(Member, "legacy_name") == before
    for field in NAME_PARTS:
        assert set(names(Member, field).values()) == {None}
    # a member without a name is neither lost by exclude() nor found by name
    assert name_queries(Member) == queries_before

    # converted in the office: identical, and with a corrected spelling
    Member.objects.filter(number="1").update(
        given_name="Jan", family_name="van der Meer", legacy_name=None
    )
    Member.objects.filter(number="8").update(given_name="Kimberly", legacy_name=None)
    assert names(Member)["8"] == "Kimberly"

    OldMember = migrate_schema(BEFORE).get_model("members", "Member")

    assert names(OldMember) == {**before, "8": "Kimberly"}

    Member = migrate_schema(MIGRATION).get_model("members", "Member")

    assert names(Member) == {**before, "8": "Kimberly"}
    assert names(Member, "legacy_name") == {**before, "8": "Kimberly"}
