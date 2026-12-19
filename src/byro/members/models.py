from collections import OrderedDict
from decimal import Decimal
from functools import reduce

from dateutil.relativedelta import relativedelta
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.db.models.fields.related import OneToOneRel
from django.db.models.functions import Coalesce, Concat, NullIf, Round, Trim
from django.urls import reverse
from django.utils.functional import classproperty
from django.utils.safestring import mark_safe
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _
from django.utils.translation import override

from byro.bookkeeping.models import Booking, Transaction
from byro.bookkeeping.special_accounts import SpecialAccounts
from byro.common.models import Configuration, LogEntry, LogTargetMixin
from byro.common.models.auditable import Auditable
from byro.common.models.choices import Choices
from byro.common.templatetags.format_with_currency import format_with_currency
from byro.members.signals import new_member_mail_information


class Field:
    field_id = str
    name = str
    description = str

    computed = bool
    read_only = bool
    registration_form = dict
    # Whether members may propose changes to this field from their member page.
    # Set from the source model's ``member_editable_fields`` in get_fields().
    editable_by_member = False

    def __init__(
        self,
        field_id,
        name,
        description,
        path,
        addition=None,
        registration_form=None,
        **kwargs,
    ):
        self.field_id = field_id
        self.base_name = name
        if addition:
            self.name = f"{name} ({addition})"
        else:
            self.name = name
        self.description = description
        self.path = path
        self.registration_form = registration_form or {}
        for k, v in kwargs.items():
            setattr(self, k, v)

    @staticmethod
    def _follow_path(start, path):
        """Follow a python.dot.path until its penultimate item, then return the
        current object and the name of the last descriptor. Allows 'func()'
        syntax to call a method along the way without arguments.

        Examples:
            _follow_path(m, 'pk')  ->  m, 'pk'
            _follow_path(m, 'profile_foo.bar')  ->  m.profile_foo, 'bar'
            _follow_path(m, 'memberships.last().start')  ->  m.memberships.last(), 'start'
        """
        target = start
        path = path.split(".")
        for p in path[:-1]:
            target = getattr(target, p.rsplit("(")[0], None)
            if p.endswith("()") and target is not None:
                target = target()
        return target, path[-1]

    def getter(self, member):
        target, prop = self._follow_path(member, self.path)
        return getattr(target, prop, None)

    def setter(self, member, value):
        if self.read_only:
            raise NotImplementedError(f"Writing to {self.path} is not supported")
        target, prop = self._follow_path(member, self.path)
        if target is None:
            raise AttributeError(f"Encountered 'None' while following {self.path}")
        setattr(target, prop, value)
        if callable(getattr(target, "save", None)):
            target.save()


class MemberTypes:
    MEMBER = "member"
    EXTERNAL = "external"


class MemberContactTypes(Choices):
    ORGANIZATION = "organization"
    PERSON = "person"
    ROLE = "role"


#: The name fields that belong to each contact type. Only these make up the
#: name of a member of that type.
NAME_FIELDS = {
    MemberContactTypes.PERSON: ("given_name", "family_name"),
    MemberContactTypes.ORGANIZATION: ("organization_name",),
    MemberContactTypes.ROLE: ("role_name",),
}
NAME_PART_FIELDS = ("given_name", "family_name", "organization_name", "role_name")
#: Every field the computed name depends on.
NAME_INPUT_FIELDS = frozenset(NAME_PART_FIELDS + ("legacy_name", "member_contact_type"))
NAME_MAX_LENGTH = 100


def _clean_name_part(value):
    """Submitted name parts without surrounding whitespace; empty means None."""
    if isinstance(value, str):
        value = value.strip()
    return value or None


def _name_part_changes(stored, resulting, own_fields, clear_others):
    changes = {
        field: value for field, value in resulting.items() if value != stored[field]
    }
    if clear_others:
        changes.update(
            {
                field: None
                for field in NAME_PART_FIELDS
                if field not in own_fields and stored[field] is not None
            }
        )
    return changes


def _name_part(field_name):
    # TRIM removes spaces only; other whitespace is stripped on input.
    return NullIf(Trim(field_name), models.Value(""))


def member_name_expression():
    """The database expression behind ``Member.name``. ``Member.compose_name``
    is its Python counterpart and has to stay in line with it."""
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
        models.When(
            member_contact_type=MemberContactTypes.PERSON,
            then=Coalesce(person, legacy_name),
        ),
        models.When(
            member_contact_type=MemberContactTypes.ORGANIZATION,
            then=Coalesce(_name_part("organization_name"), legacy_name),
        ),
        models.When(
            member_contact_type=MemberContactTypes.ROLE,
            then=Coalesce(_name_part("role_name"), legacy_name),
        ),
        default=legacy_name,
        output_field=models.CharField(max_length=NAME_MAX_LENGTH),
    )


class MemberQuerySet(models.QuerySet):
    def with_active_membership(self):
        return (
            self.filter(
                Q(memberships__start__lte=now().date())
                & (
                    Q(memberships__end__isnull=True)
                    | Q(memberships__end__gte=now().date())
                )
            )
            .order_by("-id")
            .distinct()
        )

    def with_balance(self):
        """Annotate ``current_balance``, the same value as ``Member.balance``.

        The balance is a correlated subquery rather than an aggregate over
        ``bookings``, so that joins on other relations (memberships, change
        proposals) cannot multiply it. It is rounded to cents because SQLite
        sums decimals as floats, which leaves rests like -4.4e-16 for a
        member who has paid in full."""
        fees_receivable = SpecialAccounts.fees_receivable
        credit = Q(credit_account=fees_receivable)
        debit = Q(debit_account=fees_receivable)
        zero = Decimal("0.00")
        balances = (
            Booking.objects.filter(
                credit | debit,
                member=models.OuterRef("pk"),
                transaction__value_datetime__lte=now(),
            )
            .values("member")
            .annotate(
                balance=models.Sum("amount", filter=credit, default=zero)
                - models.Sum("amount", filter=debit, default=zero)
            )
            .values("balance")
        )
        return self.annotate(
            current_balance=Round(
                Coalesce(models.Subquery(balances), models.Value(zero)), 2
            )
        )


class MemberManager(models.Manager):
    def get_queryset(self):
        return MemberQuerySet(self.model, using=self._db).filter(
            membership_type=MemberTypes.MEMBER
        )

    def with_active_membership(self):
        return self.get_queryset().with_active_membership()


class AllMemberManager(models.Manager):
    pass


def get_next_member_number():
    all_numbers = Member.all_objects.all().values_list("number", flat=True)
    numeric_numbers = [n for n in all_numbers if n is not None and n.isdigit()]
    try:
        return max(int(n) for n in numeric_numbers) + 1
    except Exception:
        return 1


def get_member_data(obj):
    if hasattr(obj, "get_member_data"):
        return obj.get_member_data()
    # While a member's previous name is in use, "name" already shows it.
    return [
        (field.verbose_name, str(getattr(obj, field.name)))
        for field in obj._meta.fields
        if field.name
        not in (
            "id",
            "created_by",
            "modified_by",
            "created",
            "modified",
            "member",
            "legacy_name",
        )
    ]


class Member(Auditable, models.Model, LogTargetMixin):
    LOG_TARGET_BASE = "byro.members"

    number = models.CharField(
        max_length=100,
        verbose_name=_("Membership number/ID"),
        null=True,
        blank=True,
        db_index=True,
    )
    # Computed by the database from the name fields of the contact type, with
    # the previous name as fallback. Read-only: write the name fields instead.
    name = models.GeneratedField(
        expression=member_name_expression(),
        output_field=models.CharField(max_length=NAME_MAX_LENGTH),
        db_persist=True,
        null=True,
        # Leave it out of dumps, loaddata would pass it to Member().
        serialize=False,
        verbose_name=_("Name"),
    )
    given_name = models.CharField(
        max_length=100, verbose_name=_("Given name(s)"), null=True, blank=True
    )
    family_name = models.CharField(
        max_length=100, verbose_name=_("Family name"), null=True, blank=True
    )
    organization_name = models.CharField(
        max_length=100, verbose_name=_("Organization name"), null=True, blank=True
    )
    role_name = models.CharField(
        max_length=100, verbose_name=_("Role name"), null=True, blank=True
    )
    # The name as entered before the name fields existed. Only used until the
    # name of a member is converted; new members never get one.
    legacy_name = models.CharField(
        max_length=100, verbose_name=_("Previous name"), null=True, blank=True
    )
    direct_address_name = models.CharField(
        max_length=100, verbose_name=_("Name for direct address"), null=True, blank=True
    )
    order_name = models.CharField(
        max_length=100, verbose_name=_("Name (sort order)"), null=True, blank=True
    )
    address = models.TextField(
        max_length=300, verbose_name=_("Address"), null=True, blank=True
    )
    email = models.EmailField(
        max_length=200, verbose_name=_("E-Mail"), null=True, blank=True
    )
    membership_type = models.CharField(max_length=40, default=MemberTypes.MEMBER)
    member_contact_type = models.CharField(
        max_length=MemberContactTypes.max_length,
        verbose_name=_("Contact type"),
        choices=MemberContactTypes.choices,
        default=MemberContactTypes.PERSON,
    )

    form_title = _("Member")
    # Fields members may propose changes to from their member page.
    member_editable_fields = ("name", "address", "email")
    objects = MemberManager()
    all_objects = AllMemberManager()

    class Meta:
        ordering = ("direct_address_name", "name")

    def __init__(self, *args, **kwargs):
        # Django would accept a value for the generated name and silently drop
        # it on save. Loading from the database passes positional arguments.
        if "name" in kwargs:
            raise TypeError(
                "Member.name is computed from given_name, family_name, "
                "organization_name or role_name and cannot be set."
            )
        super().__init__(*args, **kwargs)

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "name" in update_fields:
            raise ValueError(
                "Member.name is computed from given_name, family_name, "
                "organization_name or role_name and cannot be saved."
            )
        adding = self._state.adding
        super().save(*args, **kwargs)
        # After an UPDATE, Django 5.2 keeps the old value of a generated field.
        # Dropping it lets the next access load the current one, so saving
        # itself needs no extra query. An INSERT returns the value directly.
        if not adding and (
            update_fields is None or NAME_INPUT_FIELDS.intersection(update_fields)
        ):
            self.__dict__.pop("name", None)

    @staticmethod
    def compose_name(contact_type, parts, legacy_name=None):
        """The name ``member_name_expression()`` computes for these values,
        for members that are not saved yet. ``parts`` maps name fields to
        their values; missing fields count as empty."""

        def part(field_name):
            return (parts.get(field_name) or "").strip(" ") or None

        if contact_type == MemberContactTypes.PERSON:
            name = (
                f"{part('given_name') or ''} {part('family_name') or ''}".strip(" ")
                or None
            )
        elif contact_type in NAME_FIELDS:
            name = part(NAME_FIELDS[contact_type][0])
        else:
            name = None
        return legacy_name if name is None else name

    @property
    def composed_name(self):
        """The name of this member from its current, possibly unsaved, values."""
        return self.compose_name(
            self.member_contact_type,
            {field: getattr(self, field) for field in NAME_PART_FIELDS},
            self.legacy_name,
        )

    @property
    def has_legacy_name(self):
        """Whether the name of this member still comes from the time before
        the name fields existed. A previous name of spaces only counts as
        empty."""
        return bool((self.legacy_name or "").strip(" "))

    def name_changes(
        self, submitted, contact_type=None, *, allow_rename=False, allow_clear=False
    ):
        """Check submitted name fields and return the resulting changes as
        ``{field: value}``, without changing anything.

        ``submitted`` holds only the name fields that were actually submitted;
        a missing field stays as it is, a submitted empty one is cleared.
        ``contact_type`` is the submitted contact type, if any. The changes
        can contain the name fields, ``legacy_name`` and
        ``member_contact_type``; the caller applies all of them in one save.

        A previous name is replaced only by an identical name, unless
        ``allow_rename`` is set (confirmed office preview). An existing name
        is removed only with ``allow_clear`` (office data form) and never by
        a change of the contact type. Raises ``ValidationError`` keyed by
        field.
        """
        target_type = contact_type or self.member_contact_type
        if target_type not in NAME_FIELDS:
            raise ValidationError(
                {
                    "member_contact_type": ValidationError(
                        _("Unknown contact type."), code="unknown_contact_type"
                    )
                }
            )
        own_fields = NAME_FIELDS[target_type]
        stored = {field: getattr(self, field) for field in NAME_PART_FIELDS}
        values = {
            field: _clean_name_part(value)
            for field, value in submitted.items()
            if field in NAME_PART_FIELDS
        }
        errors = {
            field: ValidationError(
                _("This field does not belong to the selected contact type."),
                code="contradiction",
            )
            for field, value in values.items()
            if field not in own_fields and value is not None and value != stored[field]
        }
        if errors:
            raise ValidationError(errors)

        resulting = {field: values.get(field, stored[field]) for field in own_fields}
        new_name = self.compose_name(target_type, resulting)
        adding = self.pk is None
        type_changed = not adding and target_type != self.member_contact_type
        changes = {}

        if self.has_legacy_name:
            if all(values.get(field) is None for field in own_fields):
                # Nothing to take over: the previous name stays in use.
                new_name = None
            else:
                missing = [field for field in own_fields if field not in values]
                if missing:
                    raise ValidationError(
                        {
                            field: ValidationError(
                                _(
                                    "To replace the previous name, submit this "
                                    "field as well (it may be empty)."
                                ),
                                code="incomplete",
                            )
                            for field in missing
                        }
                    )
                if not allow_rename and new_name != self.legacy_name.strip(" "):
                    raise ValidationError(
                        {
                            own_fields[0]: ValidationError(
                                _(
                                    "The new name differs from the previous name. "
                                    "A different name can only be taken over in "
                                    "the office, after checking the preview."
                                ),
                                code="differs",
                            )
                        }
                    )
                changes.update(
                    _name_part_changes(stored, resulting, own_fields, clear_others=True)
                )
                changes["legacy_name"] = None
        else:
            current_name = self.compose_name(self.member_contact_type, stored)
            if not adding and current_name is not None and new_name is None:
                if type_changed:
                    raise ValidationError(
                        {
                            own_fields[0]: ValidationError(
                                _(
                                    "Changing the contact type would remove the "
                                    "name. Enter the name for the new contact type."
                                ),
                                code="type_change_removes_name",
                            )
                        }
                    )
                if not allow_clear:
                    raise ValidationError(
                        {
                            own_fields[0]: ValidationError(
                                _("The name cannot be removed here."),
                                code="clear_not_allowed",
                            )
                        }
                    )
            changes.update(
                _name_part_changes(
                    stored, resulting, own_fields, clear_others=adding or type_changed
                )
            )
            if new_name is not None and self.legacy_name is not None:
                changes["legacy_name"] = None

        if new_name is not None and len(new_name) > NAME_MAX_LENGTH:
            raise ValidationError(
                {
                    own_fields[-1]: ValidationError(
                        _(
                            "The full name can have at most %(max)d characters, "
                            "including the space between the parts."
                        ),
                        code="too_long",
                        params={"max": NAME_MAX_LENGTH},
                    )
                }
            )
        if type_changed:
            changes["member_contact_type"] = target_type
        return changes

    @classproperty
    def profile_classes(cls) -> list:
        return [
            related.related_model
            for related in cls._meta.related_objects
            if isinstance(related, OneToOneRel) and related.name.startswith("profile_")
        ]

    @property
    def profiles(self) -> list:
        return [
            getattr(self, related.name)
            for related in self._meta.related_objects
            if isinstance(related, OneToOneRel) and related.name.startswith("profile_")
        ]

    @classmethod
    def get_query_for_search(cls, search):
        search_parts = search.strip().split()
        query = models.Q()
        for part in search_parts:
            query |= models.Q(name__icontains=part)
            query |= models.Q(profile_profile__nick__icontains=part)
            query |= models.Q(number=search)
        return query

    @classmethod
    def get_fields(cls):
        result = []

        result.append(
            Field(
                "_internal_id",
                _("Internal database ID"),
                "",
                "pk",
                computed=True,
                read_only=True,
            )
        )
        result.append(
            Field(
                "_internal_active",
                _("Member active?"),
                "",
                "is_active",
                computed=True,
                read_only=True,
            )
        )
        result.append(
            Field(
                "_internal_balance",
                _("Account balance"),
                "",
                "balance",
                computed=True,
                read_only=True,
            )
        )
        result.append(
            Field(
                "_internal_last_transaction",
                _("Last Member Fee Transaction Timestamp"),
                "",
                "last_membership_fee_transaction_timestamp",
                computed=True,
                read_only=True,
            )
        )

        reg_form = Configuration.get_solo().registration_form or []
        form_config = {entry["name"]: entry for entry in reg_form}

        profile_map = {
            profile.related_model: profile.name
            for profile in cls._meta.related_objects
            if isinstance(profile, OneToOneRel) and profile.name.startswith("profile_")
        }

        for model in [cls, Membership] + cls.profile_classes:
            # Models (core or plugin) may declare which of their fields members
            # are allowed to propose changes to via ``member_editable_fields``.
            editable_fields = set(getattr(model, "member_editable_fields", ()) or ())
            for field in model._meta.fields:
                if field.name in ("id", "member") or (
                    model is Member and field.name in ("membership_type", "legacy_name")
                ):
                    continue

                f_id = "{}__{}".format(
                    SPECIAL_NAMES.get(model, model.__name__), field.name
                )
                f_name = field.verbose_name or field.name
                f_addition = None

                if issubclass(model, cls):
                    f_path = field.name
                elif model is Membership:
                    f_path = f"memberships.last().{field.name}"
                    f_addition = _("Current membership")
                else:
                    f_path = f"{profile_map[model]}.{field.name}"
                    f_addition = model.__name__

                result.append(
                    Field(
                        f_id,
                        f_name,
                        "",
                        f_path,
                        addition=f_addition,
                        registration_form=form_config.get(f_id, None),
                        computed=field.generated,
                        read_only=field.generated,
                        editable_by_member=field.name in editable_fields,
                    )
                )

        return OrderedDict([(f.field_id, f) for f in result])

    def _calc_balance(
        self,
        liability_cutoff=None,
        asset_cutoff=None,
        liability_start=None,
        asset_start=None,
    ) -> Decimal:
        _now = now()
        fees_receivable_account = SpecialAccounts.fees_receivable
        qs = Booking.objects.filter(member=self)
        debits = qs.filter(
            debit_account=fees_receivable_account,
            transaction__value_datetime__lte=liability_cutoff or _now,
        )
        if liability_start:
            debits = debits.filter(transaction__value_datetime__gte=liability_start)
        credits = qs.filter(
            credit_account=fees_receivable_account,
            transaction__value_datetime__lte=asset_cutoff or _now,
        )
        if asset_start:
            credits = credits.filter(transaction__value_datetime__gte=asset_start)
        liability = debits.aggregate(liability=models.Sum("amount"))[
            "liability"
        ] or Decimal("0.00")
        asset = credits.aggregate(asset=models.Sum("amount"))["asset"] or Decimal(
            "0.00"
        )
        return asset - liability

    @property
    def balance(self) -> Decimal:
        return self._calc_balance()

    def _calc_last_membership_fee_transaction_timestamp(self):
        _now = now()
        fees_receivable_account = SpecialAccounts.fees_receivable
        qs = Booking.objects.filter(
            Q(debit_account=fees_receivable_account)
            | Q(credit_account=fees_receivable_account),
            member=self,
            transaction__value_datetime__lte=_now,
        )
        return qs.aggregate(last_transaction=models.Max("transaction__value_datetime"))[
            "last_transaction"
        ]

    @property
    def last_membership_fee_transaction_timestamp(self):
        return self._calc_last_membership_fee_transaction_timestamp()

    def create_balance(self, start, end, commit=True, create_if_zero=True):
        if self.balances.exists():
            if self.balances.filter(
                models.Q(
                    models.Q(start__lte=start) & models.Q(end__gte=start)
                )  # start overlaps
                | models.Q(
                    models.Q(start__lte=end) & models.Q(end__gte=end)
                )  # end overlaps
            ).exists():
                raise Exception(
                    "Cannot create overlapping balance: {} from {} to {}".format(
                        self, start, end
                    )
                )
        amount = self._calc_balance(
            liability_cutoff=end,
            asset_cutoff=end,
            liability_start=start,
            asset_start=start,
        )
        if not amount and not create_if_zero:
            return
        balance = MemberBalance(member=self, start=start, end=end, amount=amount)
        if commit is True:
            balance.save()
        return balance

    def statute_barred_debt(self, future_limit=None) -> Decimal:
        future_limit = future_limit or relativedelta()
        limit = (
            relativedelta(months=Configuration.get_solo().liability_interval)
            - future_limit
        )
        last_unenforceable_date = (
            now().replace(month=12, day=31) - limit - relativedelta(years=1)
        )
        return max(Decimal("0.00"), -self._calc_balance(last_unenforceable_date))

    @property
    def donation_balance(self) -> Decimal:
        return self.donations.aggregate(donations=models.Sum("amount"))[
            "donations"
        ] or Decimal("0.00")

    @property
    def donations(self):
        return Booking.objects.filter(
            credit_account=SpecialAccounts.donations,
            member=self,
            transaction__value_datetime__lte=now(),
        )

    @property
    def fee_payments(self):
        return Booking.objects.filter(
            debit_account=SpecialAccounts.fees_receivable,
            member=self,
            transaction__value_datetime__lte=now(),
        )

    @property
    def is_active(self):
        if not self.memberships.count():
            return False
        for membership in self.memberships.all():
            if membership.start <= now().date() and (
                membership.end is None or membership.end >= now().date()
            ):
                return True
        return False

    @property
    def record_disclosure_email(self):
        from byro.mails import default
        from byro.mails.models import MailTemplate

        config = Configuration.get_solo()
        template = config.record_disclosure_template or MailTemplate(
            subject=default.RECORD_DISCLOSURE_SUBJECT,
            text=default.RECORD_DISCLOSURE_TEXT,
        )
        data = get_member_data(self)
        for profile in self.profiles:
            data += get_member_data(profile)
        key_value_data = [d for d in data if len(d) == 2 and not isinstance(d, str)]
        text_data = [d for d in data if isinstance(d, str)]
        key_length = min(max(len(d[0]) for d in key_value_data), 20)
        key_value_text = []
        for key, value in key_value_data:
            key = (key + ":").ljust(key_length) + " "
            value = value.strip()
            if value in [None, "None", ""]:
                value = "-"
            if isinstance(value, str) and "\n" in value:
                value = "\n".join(
                    [" " * (key_length + 1) + line for line in value.split("\n")]
                ).strip()
            key_value_text.append(key + value)
        key_value_text = "\n".join(key_value_text)
        if text_data:
            key_value_text += "\n" + "\n".join(text_data)
        context = {
            "association_name": config.name,
            "data": key_value_text,
            "number": self.number,
            "balance": format_with_currency(self.balance, long_form=True),
        }
        return template.to_mail(member=self, context=context, save=False)

    @property
    def welcome_email(self):
        """The welcome mail for this member with their current data, not
        saved yet. None if no welcome template is configured.

        Raises SendMailException if the template cannot be rendered or a
        receiver of new_member_mail_information fails.
        """
        from byro.mails.send import SendMailException

        config = Configuration.get_solo()
        template = config.welcome_member_template
        if not template:
            return None
        # The plugin lines are part of the mail, so they use the language the
        # mail is rendered in, not the language of the current request.
        with override(config.language):
            responses = new_member_mail_information.send_robust(sender=self)
            information = [
                str(response)
                for _receiver, response in responses
                if response and not isinstance(response, Exception)
            ]
        # Failures are raised outside the override, so the office user reads
        # the error in the language of the request.
        for _receiver, response in responses:
            if isinstance(response, Exception):
                raise SendMailException(
                    _(
                        "A plugin could not add its information to the welcome mail: {error}"
                    ).format(error=response)
                )
        context = {
            "name": config.name,
            "contact": config.mail_from,
            "number": self.number,
            "member_name": self.name,
            "additional_information": "\n".join(information).strip(),
        }
        return template.to_mail(member=self, context=context, save=False)

    @transaction.atomic
    def update_liabilites(self):
        src_account = SpecialAccounts.fees
        dst_account = SpecialAccounts.fees_receivable

        config = Configuration.get_solo()

        # Step 1: Identify all dates and amounts that should be due at those dates
        #  (in python, store as a list; hits database once to get list of memberships)
        # Step 2: Find all due amounts within the data ranges, ignore reversed liabilities
        #  (hits database)
        # Step 3: Compare due date and amounts with list from step 1
        #  (in Python)
        # Step 4: Cancel all liabilities that didn't match in step 3
        #  (hits database, once per mismatch)
        # Step 5: Add all missing liabilities
        #  (hits database, once per new due)
        # Step 6: Find and cancel all liabilities outside of membership dates, replaces remove_future_liabilites_on_leave()
        #  (hits database, once for search, once per stray liability)

        dues = set()
        membership_ranges = []
        _now = now()
        _from = config.accounting_start

        # Step 1
        for membership in self.memberships.all():
            if not membership.amount:
                continue
            membership_range, membership_dues = membership.get_dues(
                _now=_now, _from=_from
            )
            membership_ranges.append(membership_range)
            dues |= membership_dues

        # Step 2
        dues_qs = Booking.objects.filter(
            member=self,
            credit_account=src_account,
            transaction__reversed_by__isnull=True,
        )
        if _from is not None:
            dues_qs = dues_qs.filter(transaction__value_datetime__gte=_from)
        if membership_ranges:
            date_range_q = reduce(
                lambda a, b: a | b,
                [
                    models.Q(transaction__value_datetime__gte=start)
                    & models.Q(transaction__value_datetime__lte=end)
                    for start, end in membership_ranges
                ],
            )
            dues_qs = dues_qs.filter(date_range_q)
        dues_in_db = {  # Must be a dictionary instead of set, to retrieve b later on
            (b.transaction.value_datetime.date(), b.amount): b for b in dues_qs.all()
        }

        # Step 3
        dues_in_db_as_set = set(dues_in_db.keys())
        wrong_dues_in_db = dues_in_db_as_set - dues
        missing_dues = dues - dues_in_db_as_set

        # Step 4
        for wrong_due in sorted(wrong_dues_in_db):
            booking = dues_in_db[wrong_due]
            booking.transaction.reverse(
                memo=_("Due amount canceled because of change in membership amount"),
                user_or_context="internal: update_liabilites, membership amount changed",
            )

        # Step 5:
        for date, amount in sorted(missing_dues):
            t = Transaction.objects.create(
                value_datetime=date,
                booking_datetime=_now,
                memo=_("Membership due"),
                user_or_context="internal: update_liabilites, add missing liabilities",
            )
            t.credit(
                account=src_account,
                amount=amount,
                member=self,
                user_or_context="internal: update_liabilites, add missing liabilities",
            )
            t.debit(
                account=dst_account,
                amount=amount,
                member=self,
                user_or_context="internal: update_liabilites, add missing liabilities",
            )
            t.save()

        # Step 6:
        stray_liabilities_qs = Booking.objects.filter(
            member=self,
            credit_account=src_account,
            transaction__reversed_by__isnull=True,
        )
        if _from is not None:
            stray_liabilities_qs = stray_liabilities_qs.filter(
                transaction__value_datetime__gte=_from
            )
        if membership_ranges:
            stray_liabilities_qs = stray_liabilities_qs.exclude(date_range_q)
        stray_liabilities_qs = stray_liabilities_qs.prefetch_related("transaction")
        for stray_liability in stray_liabilities_qs.all():
            stray_liability.transaction.reverse(
                memo=_("Due amount outside of membership canceled"),
                user_or_context="internal: update_liabilites, reverse stray liabilities",
            )

    @transaction.atomic
    def adjust_balance(self, user_or_context, memo, amount, from_, to_, value_datetime):
        now_ = now()

        if not amount:
            return False

        if amount < 0:
            amount = -amount
            from_, to_ = to_, from_

        from_member = self if from_ == SpecialAccounts.fees_receivable else None
        to_member = self if to_ == SpecialAccounts.fees_receivable else None

        t = Transaction.objects.create(
            value_datetime=value_datetime,
            booking_datetime=now_,
            user_or_context=user_or_context,
            memo=memo,
        )
        t.debit(
            account=to_,
            member=to_member,
            amount=amount,
            user_or_context=user_or_context,
        )
        t.credit(
            account=from_,
            member=from_member,
            amount=amount,
            user_or_context=user_or_context,
        )

        return True

    def update_name_fields(self, force=False, save=True):
        self.update_order_name(force=force, save=save)
        self.update_direct_address_name(force=force, save=save)

    def update_order_name(self, force=False, save=True):
        if not self.order_name or force:
            name_parts = self.name.split()
            config = Configuration.get_solo()
            self.order_name = (
                name_parts[0]
                if config.default_order_name == "first"
                else name_parts[-1]
            )
            if save:
                self.save()

    def update_direct_address_name(self, force=False, save=True):
        if not self.direct_address_name or force:
            name_parts = self.name.split()
            config = Configuration.get_solo()
            self.direct_address_name = (
                name_parts[0]
                if config.default_direct_address_name == "first"
                else name_parts[-1]
            )
            if save:
                self.save()

    def __str__(self):
        # The generated name cannot be read before the first save.
        name = self.composed_name if self.pk is None else self.name
        return f"Member {self.number} ({name})"

    def get_absolute_url(self):
        return reverse("office:members.data", kwargs={"pk": self.pk})

    def get_object_icon(self):
        return mark_safe('<i class="fa fa-user"></i> ')

    def log_entries(self):
        own_entries = [e.pk for e in super().log_entries()]
        ms_entries = [e.pk for m in self.memberships.all() for e in m.log_entries()]
        return LogEntry.objects.filter(pk__in=own_entries + ms_entries)


class FeeIntervals:
    MONTHLY = 1
    QUARTERLY = 3
    BIANNUAL = 6
    ANNUALLY = 12

    @classproperty
    def choices(cls):
        return (
            (cls.MONTHLY, _("monthly")),
            (cls.QUARTERLY, _("quarterly")),
            (cls.BIANNUAL, _("biannually")),
            (cls.ANNUALLY, _("annually")),
        )


class MembershipType(Auditable, models.Model):
    name = models.CharField(max_length=200, verbose_name=_("name"))
    amount = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name=_("amount"),
        help_text=_("Please enter the yearly fee for this membership type."),
    )


class Membership(Auditable, models.Model, LogTargetMixin):
    LOG_TARGET_BASE = "byro.members.membership"

    member = models.ForeignKey(
        to="members.Member", on_delete=models.CASCADE, related_name="memberships"
    )
    start = models.DateField(verbose_name=_("start"))
    end = models.DateField(verbose_name=_("end"), null=True, blank=True)
    amount = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        verbose_name=_("membership fee"),
        help_text=_("The amount to be paid in the chosen interval"),
    )
    interval = models.IntegerField(
        choices=FeeIntervals.choices,
        verbose_name=_("payment interval"),
        help_text=_("How often does the member pay their fees?"),
    )

    form_title = _("Membership")

    def get_absolute_url(self):
        return reverse("office:members.data", kwargs={"pk": self.member.pk})

    def get_dues(self, _now=None, _from=None):
        _now = _now or now()
        dues = set()
        end = self.end
        start = self.start
        if _from is not None and start < _from:
            start = _from
        if not end:
            try:
                end = _now.replace(day=start.day).date()
            except ValueError:
                # membership.start.day is not a valid date in our month, use last date instead
                end = (_now + relativedelta(day=1, months=1, days=-1)).date()
        date = start
        while date <= end:
            dues.add((date, self.amount))
            date += relativedelta(months=self.interval)
        return (start, end), dues


SPECIAL_NAMES = {Member: "member", Membership: "membership"}

SPECIAL_ORDER = [
    "member__number",
    "member__last_name",
    "member__first_name",
    "member__address",
    "member__email",
    "membership__start",
    "membership__interval",
    "membership__amount",
]


class MemberBalance(models.Model):
    """Member balance entries are similar in nature to invoices, describing the
    amount owed over a certain period in time.

    As they MUST NOT overlap per member, they should be created via the
    ``Member.create_balance(start, end)`` method interface.
    """

    member = models.ForeignKey(
        to="members.Member", related_name="balances", on_delete=models.PROTECT
    )
    reference = models.CharField(
        null=True,
        blank=True,
        verbose_name=_("Reference"),
        help_text=_("For example an invoice number or a payment reference"),
        unique=True,
        max_length=50,
    )
    amount = models.DecimalField(
        max_digits=8, decimal_places=2, verbose_name=_("Amount")
    )
    start = models.DateTimeField(verbose_name=_("Start"))
    end = models.DateTimeField(verbose_name=_("End"))
    state = models.CharField(
        choices=[
            ("paid", _("paid")),
            ("partial", _("partially paid")),
            ("unpaid", _("unpaid")),
        ],
        default="unpaid",
        max_length=7,
    )
