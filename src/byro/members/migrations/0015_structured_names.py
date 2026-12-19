# Written by hand: makemigrations cannot tell that "name" was renamed, because
# a field of that name still exists afterwards. It would emit an AlterField to
# a GeneratedField, which Django's schema editor rejects.

from django.db import migrations, models
from django.db.models.functions import Coalesce, Concat, NullIf, Trim


def name_expression():
    """Frozen copy of ``member_name_expression()`` at the time of this
    migration."""

    def part(field_name):
        return NullIf(Trim(field_name), models.Value(""))

    person = NullIf(
        Trim(
            Concat(
                Coalesce(Trim("given_name"), models.Value("")),
                models.Value(" "),
                Coalesce(Trim("family_name"), models.Value("")),
            )
        ),
        models.Value(""),
    )
    legacy_name = models.F("legacy_name")
    return models.Case(
        models.When(member_contact_type="person", then=Coalesce(person, legacy_name)),
        models.When(
            member_contact_type="organization",
            then=Coalesce(part("organization_name"), legacy_name),
        ),
        models.When(
            member_contact_type="role", then=Coalesce(part("role_name"), legacy_name)
        ),
        default=legacy_name,
        output_field=models.CharField(max_length=100),
    )


def name_field(null):
    return models.GeneratedField(
        db_persist=True,
        expression=name_expression(),
        output_field=models.CharField(max_length=100),
        null=null,
        serialize=False,
        verbose_name="Name",
    )


def copy_name_to_legacy_name(apps, schema_editor):
    """When the migration is reversed, keep the names of converted members:
    the old name column gets the name as it was shown."""
    Member = apps.get_model("members", "Member")
    Member._base_manager.update(legacy_name=models.F("name"))


class Migration(migrations.Migration):

    dependencies = [
        ("members", "0014_alter_member_options"),
    ]

    operations = [
        # Every existing name stays unchanged, for all contact types.
        migrations.RenameField(
            model_name="member", old_name="name", new_name="legacy_name"
        ),
        migrations.AlterField(
            model_name="member",
            name="legacy_name",
            field=models.CharField(
                blank=True, max_length=100, null=True, verbose_name="Previous name"
            ),
        ),
        migrations.AddField(
            model_name="member",
            name="given_name",
            field=models.CharField(
                blank=True, max_length=100, null=True, verbose_name="Given name(s)"
            ),
        ),
        migrations.AddField(
            model_name="member",
            name="family_name",
            field=models.CharField(
                blank=True, max_length=100, null=True, verbose_name="Family name"
            ),
        ),
        migrations.AddField(
            model_name="member",
            name="organization_name",
            field=models.CharField(
                blank=True, max_length=100, null=True, verbose_name="Organization name"
            ),
        ),
        migrations.AddField(
            model_name="member",
            name="role_name",
            field=models.CharField(
                blank=True, max_length=100, null=True, verbose_name="Role name"
            ),
        ),
        # The name can be NULL, so the model says null=True. SQLite cannot add
        # a stored generated column with ALTER TABLE; null=False makes Django
        # rebuild the table instead. Generated columns get no NULL constraint
        # in the DDL, so the column is nullable on every database.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="member", name="name", field=name_field(null=True)
                ),
            ],
            database_operations=[
                migrations.AddField(
                    model_name="member", name="name", field=name_field(null=False)
                ),
            ],
        ),
        migrations.RunPython(migrations.RunPython.noop, copy_name_to_legacy_name),
    ]
