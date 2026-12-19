import collections
import collections.abc
import csv
import hashlib
from datetime import datetime, time
from decimal import Decimal
from functools import partial
from itertools import chain

import dateparser
import unicodecsv
from chardet import UniversalDetector
from dateutil.relativedelta import relativedelta
from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, F, Q, Value
from django.db.models.functions import Coalesce, Length, Lower, NullIf, Trim
from django.dispatch import receiver
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _
from django.utils.translation import override
from django.views.generic import DetailView, FormView, ListView, TemplateView, View
from django.views.generic.list import (
    MultipleObjectMixin,
    MultipleObjectTemplateResponseMixin,
)

from byro.bookkeeping.models import Booking
from byro.bookkeeping.special_accounts import SpecialAccounts
from byro.common.models import Configuration, LogEntry
from byro.common.templatetags.format_with_currency import format_with_currency
from byro.mails import default
from byro.mails.forms import MemberPGPFingerprintForm, MemberPGPKeyUploadForm
from byro.mails.models import EMail, MailTemplate, MemberPGPKey, PGPKeySource
from byro.mails.pgp import import_member_key, normalize_fingerprint
from byro.mails.registration import PGP_REGISTRATION_FIELD
from byro.mails.send import SendMailException
from byro.members.forms import CreateMemberForm, MemberDataForm, MemberNameTakeoverForm
from byro.members.models import NAME_PART_FIELDS, Member, Membership, MemberTypes
from byro.members.signals import (
    leave_member,
    leave_member_mail_information,
    leave_member_office_mail_information,
    new_member,
    new_member_office_mail_information,
    update_member,
)
from byro.members.timeline import (
    augment_timeline,
    get_document_timeline,
    get_finance_timeline,
    get_mail_timeline,
    get_ops_timeline,
    sorted_merge,
)
from byro.office.signals import (
    member_dashboard_tile,
    member_list_importers,
    member_view,
)
from byro.public.models import model_field_for

from .documents import DocumentUploadForm


class MemberView(DetailView):
    context_object_name = "member"
    model = Member

    def get_member(self):
        return Member.all_objects.get(pk=self.kwargs.get("pk"))

    def get_queryset(self):
        return Member.all_objects.all()

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(*args, **kwargs)
        responses = [
            r[1]
            for r in member_view.send_robust(self.get_object(), request=self.request)
        ]
        ctx["member_views"] = responses
        ctx["member"] = self.get_member()
        ctx["pending_change_count"] = self.get_member().change_proposals.count()
        return ctx


class MemberListMixin:
    def get_members_queryset(self, search=None, _filter="active"):
        qs = (
            Member.objects.all()
            .annotate(pending_changes_count=Count("change_proposals"))
            .with_balance()
        )
        if search:
            qs = qs.filter(Member.get_query_for_search(search))

        # Logic:
        #  + Active members have membership with start <= today and (end is null or end >= today)
        active_q = Q(memberships__start__lte=now().date()) & (
            Q(memberships__end__isnull=True) | Q(memberships__end__gte=now().date())
        )
        inactive_q = ~active_q
        if _filter == "all":
            pass
        elif _filter == "negbalance":
            qs = qs.filter(current_balance__lt=0)
        elif _filter == "pending":
            qs = qs.filter(change_proposals__isnull=False)
        elif _filter == "inactive":
            qs = qs.filter(inactive_q)
        elif _filter == "legacy_name":
            # Names from before the name fields that are not converted yet. A
            # previous name of spaces only counts as empty.
            qs = (
                qs.filter(legacy_name__isnull=False)
                .alias(legacy_name_trimmed=Trim("legacy_name"))
                .exclude(legacy_name_trimmed="")
            )
        else:  # Default to 'active'
            qs = qs.filter(active_q)
        return qs.order_by("-id").distinct()


_BALANCE_REFRESH_LOCK = "byro_balance_refresh_running"
_BALANCE_REFRESH_LOCK_TIMEOUT = 60 * 60  # 1 hour safety expiry


def _run_balance_refresh():
    from django.core.cache import cache

    if not cache.add(_BALANCE_REFRESH_LOCK, True, _BALANCE_REFRESH_LOCK_TIMEOUT):
        return
    try:
        for member in Member.objects.all():
            member.update_liabilites()
    finally:
        cache.delete(_BALANCE_REFRESH_LOCK)


_member_number = NullIf("number", Value(""))

#: Sort keys of the member list and the expressions each one orders by. A
#: leading "-" in the ``sort`` parameter reverses the order. Empty values
#: count as missing, so that they sort last like NULL.
MEMBER_LIST_SORTING = {
    # Shorter numbers first, so that 2 comes before 10.
    "number": (Length(_member_number), _member_number),
    # Lower() keeps "van Dijk" between A and Z. Letters outside ASCII follow
    # the database: PostgreSQL uses its collation, SQLite sorts them after Z.
    "name": (
        Lower(Coalesce(NullIf("order_name", Value("")), NullIf("name", Value("")))),
        F("name"),
    ),
    "balance": (F("current_balance"),),
}


class MemberListView(MemberListMixin, ListView):
    template_name = "office/member/list.html"
    context_object_name = "members"
    model = Member
    paginate_by = 50

    @cached_property
    def sort(self):
        """The requested sort parameter, or "" if it is not a known sort key."""
        sort = self.request.GET.get("sort", "")
        return sort if sort.removeprefix("-") in MEMBER_LIST_SORTING else ""

    def get_queryset(self):
        search = self.request.GET.get("q")
        _filter = self.request.GET.get("filter", "active")
        qs = self.get_members_queryset(search, _filter)
        if self.sort:
            descending = self.sort.startswith("-")
            expressions = MEMBER_LIST_SORTING[self.sort.removeprefix("-")]
            qs = qs.order_by(
                *(
                    e.desc(nulls_last=True) if descending else e.asc(nulls_last=True)
                    for e in expressions
                ),
                "pk",
            )
        return qs

    def get_context_data(self, **kwargs):
        from django.core.cache import cache

        context = super().get_context_data(**kwargs)
        context["balance_refresh_running"] = bool(cache.get(_BALANCE_REFRESH_LOCK))
        context["sort"] = self.sort
        context["sort_columns"] = {
            key: {
                "direction": (
                    "ascending"
                    if self.sort == key
                    else "descending" if self.sort == f"-{key}" else ""
                ),
                "next": f"-{key}" if self.sort == key else key,
            }
            for key in MEMBER_LIST_SORTING
        }
        return context

    def post(self, request, *args, **kwargs):
        from django.core.cache import cache

        if cache.get(_BALANCE_REFRESH_LOCK):
            messages.info(
                request,
                _("Balance refresh is already running in the background."),
            )
        else:
            import threading

            threading.Thread(target=_run_balance_refresh, daemon=True).start()
            messages.success(
                request,
                _("Balance refresh has been started in the background."),
            )
        return redirect("office:members.list")


class MemberDisclosureView(MemberListMixin, TemplateView):
    template_name = "office/member/disclosure.html"
    context_object_name = "members"
    model = Member

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["count"] = self.get_members_queryset().count()
        return context

    def post(self, request, *args, **kwargs):
        members = self.get_members_queryset()
        for member in members:
            member.record_disclosure_email.save()
        messages.success(
            request,
            _(
                "Generated {count} data disclosure emails and placed them in the outbox."
            ).format(count=len(members)),
        )
        return redirect("/members/list")


def get_balance_reminder_template(config):
    return config.balance_reminder_template or MailTemplate(
        subject=default.BALANCE_REMINDER_SUBJECT, text=default.BALANCE_REMINDER_TEXT
    )


BALANCE_REMINDER_PLACEHOLDERS = ("name", "start", "end", "amount")


def balance_reminder_amount(balance_amount):
    """The outstanding amount of a balance as shown to the member."""
    return format_with_currency(-balance_amount, long_form=True)


def render_balance_reminder_text(text, *, name, start, end, amount):
    """Fill in the placeholders of a balance reminder text.

    Raises a ValidationError if the text cannot be rendered with these values.
    """
    available = ", ".join("{%s}" % name for name in BALANCE_REMINDER_PLACEHOLDERS)
    try:
        return text.format(name=name, start=start, end=end, amount=amount)
    except KeyError as e:
        raise ValidationError(
            _(
                "Unknown placeholder: %(placeholder)s. Available placeholders: %(available)s"
            ),
            code="unknown_placeholder",
            params={"placeholder": "{%s}" % e.args[0], "available": available},
        )
    except (IndexError, AttributeError, ValueError, TypeError):
        raise ValidationError(
            _(
                "The text contains an invalid placeholder. Available placeholders: %(available)s. Write %(open)s and %(close)s for literal curly braces."
            ),
            code="invalid_placeholder",
            params={"available": available, "open": "{{", "close": "}}"},
        )


class MemberBalanceForm(forms.Form):
    start = forms.DateField(label=_("Start of balance timeframe"))
    end = forms.DateField(label=_("End of balance timeframe"))
    create_if_zero = forms.BooleanField(
        label=_("Create balances even if there was no payment due in the time chosen?"),
        required=False,
        initial=False,
    )
    balance_cutoff = forms.DecimalField(
        required=False,
        label=_("Balance cutoff"),
        help_text=_(
            "Only members with a deficit greater than this will receive an email."
        ),
        min_value=0,
    )
    subject = forms.CharField(label=_("Subject"))
    text = forms.CharField(label=_("Text"), widget=forms.Textarea)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["start"].widget.attrs["class"] = " datepicker"
        self.fields["end"].widget.attrs["class"] = " datepicker"
        # TODO: set start/end
        # The reminder template only suggests subject and text, both can be
        # changed for every run. They are shown in the language the template
        # is edited and rendered in.
        config = Configuration.get_solo()
        template = get_balance_reminder_template(config)
        with override(config.language):
            self.fields["subject"].initial = str(template.subject)
            self.fields["text"].initial = str(template.text)

    def clean_text(self):
        text = self.cleaned_data["text"]
        # Sample values of the same types as in a run, so that format specs
        # such as {start:%d.%m.%Y} are checked as well.
        render_balance_reminder_text(
            text,
            name="Name",
            start=now().date(),
            end=now().date(),
            amount=balance_reminder_amount(Decimal("-1.00")),
        )
        return text

    def clean(self):
        cleaned_data = super().clean()
        end = cleaned_data.get("end")
        start = cleaned_data.get("start")
        if end >= datetime.now().date():
            raise forms.ValidationError(_("End must be in the past!"))
        if end < start:
            raise forms.ValidationError(_("Start must be before end!"))
        return cleaned_data


class MemberBalanceView(MemberListMixin, FormView):
    template_name = "office/member/balance.html"
    context_object_name = "members"
    model = Member
    form_class = MemberBalanceForm

    def form_valid(self, form):
        members = Member.objects.with_active_membership()
        mails = errors = balance_count = 0
        start = datetime.combine(form.cleaned_data.get("start"), time(0, 0))
        end = datetime.combine(form.cleaned_data.get("end"), time(23, 59))
        create_if_zero = form.cleaned_data.get("create_if_zero")
        balance_cutoff = form.cleaned_data.get("balance_cutoff")
        text = form.cleaned_data.get("text")
        subject = form.cleaned_data.get("subject")
        template = get_balance_reminder_template(Configuration.get_solo())
        # A run that is aborted by an error leaves no balances or mails behind.
        # Balances that cannot be created for single members are counted and
        # skipped, as before.
        try:
            with transaction.atomic():
                for member in members:
                    balance = None
                    try:
                        with transaction.atomic():
                            balance = member.create_balance(
                                start=start, end=end, create_if_zero=create_if_zero
                            )
                        balance_count += 1 if balance else 0
                    except Exception:
                        errors += 1
                    # Only a deficit greater than the cutoff is reminded of.
                    if balance and balance.amount < -(balance_cutoff or 0):
                        EMail.for_member(
                            member,
                            balance=balance,
                            text=render_balance_reminder_text(
                                text,
                                name=member.name,
                                start=form.cleaned_data["start"],
                                end=form.cleaned_data["end"],
                                amount=balance_reminder_amount(balance.amount),
                            ),
                            subject=subject,
                            reply_to=template.reply_to,
                            bcc=template.bcc,
                            template=template if template.pk else None,
                        ).save()
                        mails += 1
        except ValidationError as e:
            form.add_error("text", e)
            return self.form_invalid(form)
        message = str(
            _(
                "{balance_count} balances were created and {mail_count} reminder emails were placed in the outbox."
            ).format(balance_count=balance_count, mail_count=mails)
        )
        if errors:
            message += " " + str(
                _(
                    "{errors} balances could not be created due to errors. Presumably, these members already have balances overlapping this timeframe."
                ).format(errors=errors)
            )
        messages.success(self.request, message)
        return redirect("/members/list")


class MemberListExportForm(forms.Form):
    field_list = forms.MultipleChoiceField(
        choices=[], widget=forms.CheckboxSelectMultiple
    )
    member_filter = forms.ChoiceField(
        choices=[
            ("active", _("Active members")),
            ("negbalance", _("Members with negative balance")),
            ("inactive", _("Only inactive members")),
            ("legacy_name", _("Members whose name is not converted yet")),
            ("all", _("All members")),
        ]
    )
    export_format = forms.ChoiceField(
        choices=[
            ("csv", _("CSV (Comma Separated Values)")),
            ("csv_de", _("CSV (Semicolon Separated Values, German Windows versions)")),
            # ('xlsx', _("XLSX (Excel)")),
        ]
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        fields = Member.get_fields()
        self.fields["field_list"].choices = [
            (f.field_id, f.name) for f in fields.values()
        ]
        self.fields["field_list"].initial = [
            f.field_id
            for f in fields.values()
            if f.registration_form.get("position", -1) > -1
        ]


class csv_excel_de(csv.excel):
    delimiter = ";"


def filter_excel_de(data):
    if isinstance(data, (float, Decimal)):
        return (
            f"{data:18,.2f}".replace(",", "_")
            .replace(".", ",")
            .replace("_", ".")
            .strip()
        )
    else:
        return data


class MemberListExportView(
    FormView, MemberListMixin, MultipleObjectMixin, MultipleObjectTemplateResponseMixin
):
    template_name = "office/member/list_export.html"
    context_object_name = "members"
    model = Member
    form_class = MemberListExportForm

    def dispatch(self, *args, **kwargs):
        self.object_list = self.get_queryset()
        return super().dispatch(*args, **kwargs)

    @transaction.atomic
    def form_valid(self, form):
        fields = Member.get_fields()
        selected_fields = form.cleaned_data["field_list"]
        header = collections.OrderedDict(
            [
                (f.field_id, f.name)
                for f in fields.values()
                if f.field_id in selected_fields
            ]
        )
        data = self.get_data(
            form,
            [
                (f.field_id, f.getter)
                for f in fields.values()
                if f.field_id in selected_fields
            ],
        )

        LogEntry.objects.create(
            content_type=None,
            object_id=0,
            user=self.request.user,
            action_type="byro.members.export",
            data={
                "filter": form.cleaned_data["member_filter"],
                "format": form.cleaned_data["export_format"],
                "fields": collections.OrderedDict(
                    [(f_id, str(f_name)) for (f_id, f_name) in header.items()]
                ),
            },
        )

        return self.export_csv(
            header, data, csv_format=form.cleaned_data["export_format"]
        )

    def export_csv(self, header, data, csv_format="default"):
        class EchoBOM:
            """Dummy, based on the Django docs.

            This one adds one feature: It outputs a Unicode BOM (Byte-
            Order Mark) as the first character.
            """

            def write(self, value):
                if not hasattr(self, "have_bom"):
                    self.have_bom = True
                    return "\ufeff" + value
                else:
                    return value

        def row_converter_de(row_):
            return {k: filter_excel_de(v) for (k, v) in row_.items()}

        pseudo_buffer = EchoBOM()
        writer = csv.DictWriter(
            pseudo_buffer,
            header.keys(),
            dialect={"csv_de": csv_excel_de}.get(csv_format, "excel"),
        )
        converter = {"csv_de": row_converter_de}.get(csv_format, lambda x: x)
        response = StreamingHttpResponse(
            (writer.writerow(converter(row)) for row in chain([header], data)),
            content_type="text/csv; charset=utf-8",
            charset="utf-8",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="members_{now().date()}.csv"'
        )
        return response

    def get_data(self, form, field_mapping):
        qs = self.get_members_queryset(_filter=form.cleaned_data["member_filter"])
        for m in qs.all():
            yield {f_id: f_getter(m) for (f_id, f_getter) in field_mapping}


def get_member_list_importers():
    return [r[1] for r in member_list_importers.send_robust(sender=None)]


class MemberListImportForm(forms.Form):
    importer = forms.ChoiceField(
        choices=lambda: tuple(
            (i["id"], i["label"]) for i in get_member_list_importers()
        )
    )
    upload_file = forms.FileField()


class MemberListImportView(FormView):
    template_name = "office/member/list_import.html"
    context_object_name = "members"
    model = Member
    form_class = MemberListImportForm

    def get(self, *args, **kwargs):
        return super().get(*args, **kwargs)

    def form_invalid(self, form):
        print(form.errors.as_json())
        return super().form_invalid(form)

    @transaction.atomic
    def form_valid(self, form):
        importers = {i["id"]: i for i in get_member_list_importers()}

        importer = importers[form.cleaned_data["importer"]]
        sha256sum = hashlib.sha256()
        for chunk in form.cleaned_data["upload_file"].chunks():
            sha256sum.update(chunk)

        LogEntry.objects.create(
            content_type=None,
            object_id=0,
            user=self.request.user,
            action_type="byro.members.import",
            data={
                "importer": form.cleaned_data["importer"],
                "sha256": sha256sum.hexdigest(),
            },
        )

        try:
            return importer["form_valid"](self, form)
        except MemberImportError:
            return redirect("office:members.list.import")


def get_encoding(form):
    detector = UniversalDetector()
    for chunk in form.cleaned_data["upload_file"].chunks():
        detector.feed(chunk)
        if detector.done:
            break
    detector.close()
    return detector.result["encoding"]


def create_membership(membership_parms, member):
    if membership_parms:
        for k in "start", "end":
            #  FIXME Also, we should find a way to handle dates in a generic way
            if membership_parms.get(k, None):
                membership_parms[k] = dateparser.parse(
                    membership_parms[k], languages=[settings.LANGUAGE_CODE, "en"]
                )
        Membership.objects.create(member=member, **membership_parms)


class MemberImportError(Exception):
    """Raised when an importer cannot process the uploaded file.

    Importers signal failure by raising instead of returning a redirect: a
    redirect is a normal return, so the enclosing ``transaction.atomic`` would
    commit whatever the importer wrote before it noticed the problem. Raising
    unwinds the atomic block and leaves the member data unchanged. The view
    catches this and redirects to the import form, where the error message
    added by the importer is shown.
    """


#: Import columns of the name fields, handled together for each row.
NAME_COLUMNS = {f"member__{field}": field for field in NAME_PART_FIELDS}


def import_name_columns(view, member, row_number, cells, labels):
    """Apply the name columns of one CSV row to ``member`` without saving it,
    with the same rule as the other ways of editing a name. ``cells`` maps
    field ids to the cell values of the row, ``labels`` field ids to the
    column headers. Returns whether anything changed; raises
    ``MemberImportError`` after reporting each problem."""

    def report(field_id, message):
        messages.error(
            view.request,
            _('Row {row}, column "{column}": {message}').format(
                row=row_number, column=labels[field_id], message=message
            ),
        )

    if "member__name" in cells:
        # The column may be imported again unchanged, e.g. from an export.
        value, current = cells["member__name"], member.name
        if value != current and (value or current):
            report(
                "member__name",
                _(
                    "The name is computed from the name fields and cannot be "
                    "changed in this column."
                ),
            )
            raise MemberImportError
    submitted = {
        NAME_COLUMNS[field_id]: value
        for field_id, value in cells.items()
        if field_id in NAME_COLUMNS
    }
    try:
        changes = member.name_changes(
            submitted, contact_type=cells.get("member__member_contact_type") or None
        )
    except ValidationError as e:
        for field, field_messages in e.message_dict.items():
            for message in field_messages:
                report(f"member__{field}", message)
        raise MemberImportError
    for field, value in changes.items():
        setattr(member, field, value)
    return bool(changes)


@transaction.atomic  # noqa
def default_csv_form_valid(view, form, dialect="excel"):
    mapping = None
    fields = Member.get_fields()
    encoding = get_encoding(form)

    with form.cleaned_data["upload_file"].open() as fp:
        instream = unicodecsv.DictReader(fp, dialect=dialect, encoding=encoding)

        # Row numbers as in a spreadsheet: the header is row 1.
        for row_number, indict in enumerate(instream, start=2):
            if mapping is None:
                mapping = {}
                for k in indict.keys():
                    if not k.strip():
                        continue
                    for field in fields.values():
                        if str(field.name).strip() == k.strip():
                            mapping[k.strip()] = field
                            break
                    else:
                        messages.error(
                            view.request,
                            _("Couldn't map input column '{}' to field").format(
                                k.strip()
                            ),
                        )
                        return redirect("office:members.list.import")

            do_update = False
            have_changes = False
            create_initial_balance = False
            initial_balance = None
            initial_balance_timestamp = None
            for verb_name, field in mapping.items():
                if field.field_id == "_internal_id":
                    member = Member.all_objects.filter(
                        pk=indict[verb_name.strip()]
                    ).first()
                    if member:
                        do_update = True
                        del indict[verb_name]

            if not do_update:
                member = Member.objects.create()

            membership_parms = {}
            name_cells = {}
            for k, v in indict.items():
                if k.strip() not in mapping:
                    continue
                field = mapping[k.strip()]
                if field.field_id in NAME_COLUMNS or field.field_id in (
                    "member__name",
                    "member__member_contact_type",
                ):
                    name_cells[field.field_id] = v
                    continue
                #  FIXME We're special casing the Membership here, but really Field.setter should handle that
                #  (In the case of 'member.memberships.last()' for the getter it should create a new Membership
                #  if no Membership exists.)
                if field.field_id.startswith("membership__"):
                    if v:
                        membership_parms[field.field_id.split("__", 1)[1]] = v
                else:
                    if do_update:
                        old_v = field.getter(member)
                        if old_v != v and not (old_v is None and not v):
                            field.setter(member, v)
                            have_changes = True
                    else:
                        if field.field_id == "_internal_balance":
                            if dialect == csv_excel_de:
                                v = v.replace(".", "").replace(",", ".")
                            initial_balance = Decimal(v)
                            if initial_balance != 0:
                                create_initial_balance = True
                        elif field.field_id == "_internal_last_transaction":
                            if v != "" and v is not None:
                                initial_balance_timestamp = dateparser.parse(
                                    v, languages=[settings.LANGUAGE_CODE, "en"]
                                )
                                create_initial_balance = True
                        else:
                            field.setter(member, v)

            if name_cells:
                labels = {
                    field_id: str(field.name) for field_id, field in fields.items()
                }
                labels.update(
                    {field.field_id: verb_name for verb_name, field in mapping.items()}
                )
                if import_name_columns(view, member, row_number, name_cells, labels):
                    have_changes = True

            if do_update:
                if have_changes:
                    member.log(view, ".updated")
                    member.save()
            else:
                if create_initial_balance and not initial_balance_timestamp:
                    messages.error(
                        view.request,
                        _(
                            "Either both or none columns has to be given: '{}' and '{}'"
                        ).format(
                            fields["_internal_balance"].name,
                            fields["_internal_last_transaction"].name,
                        ),
                    )
                    raise MemberImportError

                member.log(view, ".created")
                member.save()

                # FIXME Changing membership when do_update is not implemented
                if membership_parms:
                    create_membership(membership_parms, member)

                if create_initial_balance:
                    balance_changed = member.adjust_balance(
                        view,
                        "Initial Balance created by CSV Import",
                        initial_balance,
                        SpecialAccounts.fees_receivable,
                        SpecialAccounts.opening_balance,
                        initial_balance_timestamp,
                    )

                    if balance_changed:
                        member.log(
                            view, ".finance.initial_balance", balance=member.balance
                        )

    return redirect(reverse("office:members.list"))


@receiver(member_list_importers)
def default_csv_importer(sender, **kwargs):
    return {
        "id": "byro.office.members.import.default_csv",
        "label": _("Generic CSV import (Comma Separated Values)"),
        "form_valid": default_csv_form_valid,
    }


@receiver(member_list_importers)
def default_csv_importer_german(sender, **kwargs):
    return {
        "id": "byro.office.members.import.default_csv_german",
        "label": _(
            "Generic CSV import (Semicolon Separated Values, German Windows versions)"
        ),
        "form_valid": partial(default_csv_form_valid, dialect=csv_excel_de),
    }


class MemberCreateView(FormView):
    template_name = "office/member/add.html"
    form_class = CreateMemberForm

    def get_object(self):
        return Member.objects.get(pk=self.kwargs["pk"])

    @transaction.atomic
    def form_valid(self, form):
        self.form = form
        form.save()
        messages.success(
            self.request,
            _("The member was added, please edit additional details if applicable."),
        )
        form.instance.log(self, ".created")

        responses = new_member.send_robust(sender=form.instance)
        for _receiver, response in responses:
            if isinstance(response, Exception):
                messages.warning(
                    self.request,
                    _("Some post processing steps could not be completed: ")
                    + str(response),
                )
        config = Configuration.get_solo()

        if form.instance.email:
            welcome_email = form.instance.welcome_email
            if welcome_email:
                welcome_email.save()
        if config.welcome_office_template:
            context = {"member_name": form.instance.name}
            responses = [
                r[1]
                for r in new_member_office_mail_information.send_robust(
                    sender=form.instance
                )
                if r
            ]
            context["additional_information"] = "\n".join(responses).strip()
            config.welcome_office_template.to_mail(
                email=config.backoffice_mail, context=context
            )
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        result = super().get_context_data(**kwargs)
        config = Configuration.get_solo()
        result["name_config"] = {
            "order": config.default_order_name,
            "direct": config.default_direct_address_name,
        }
        return result

    def get_success_url(self):
        return reverse("office:members.data", kwargs={"pk": self.form.instance.pk})


class MemberDashboardView(MemberView):
    template_name = "office/member/dashboard.html"

    def get_context_data(self, *args, **kwargs):
        context = super().get_context_data(*args, **kwargs)
        obj = self.get_object()
        if not obj.memberships.count():
            return context
        first = obj.memberships.first().start
        delta = now().date() - first
        context["member_since"] = {
            "days": int(delta.total_seconds() / (60 * 60 * 24)),
            "years": int(round(delta.days / 365, 1)),
            "first": first,
        }
        context["current_membership"] = {
            "amount": obj.memberships.last().amount,
            "interval": obj.memberships.last().get_interval_display(),
        }
        context["statute_barred_debt"] = {"now": obj.statute_barred_debt()}
        context["statute_barred_debt"]["in1year"] = (
            obj.statute_barred_debt(relativedelta(years=1))
            - context["statute_barred_debt"]["now"]
        )

        context["tiles"] = []
        for __, response in member_dashboard_tile.send(self.request, member=obj):
            if not response:
                continue
            if isinstance(response, collections.abc.Mapping):
                context["tiles"].append(response)

        return context


class MemberDataView(MemberView):
    template_name = "office/member/data.html"

    def _instantiate(
        self,
        form_class,
        member,
        profile_class=None,
        instance=None,
        prefix=None,
        empty=False,
    ):
        params = {
            "instance": (
                (
                    getattr(
                        member,
                        profile_class._meta.get_field("member").related_query_name(),
                    )
                    if profile_class
                    else instance
                )
                if not empty
                else None
            ),
            "prefix": prefix
            or (
                profile_class.__name__
                if profile_class
                else instance.__class__.__name__ + "_" if instance else "member_"
            ),
            "data": self.request.POST if self.request.method == "POST" else None,
        }
        return form_class(**params)

    def get_forms(self):
        obj = self.get_object()
        membership_create_form = forms.modelform_factory(
            Membership, fields=["start", "end", "interval", "amount"]
        )
        for key in membership_create_form.base_fields:
            membership_create_form.base_fields[key].required = False
        return (
            [
                self._instantiate(
                    forms.modelform_factory(
                        Member,
                        form=MemberDataForm,
                        exclude=["membership_type", "legacy_name"],
                    ),
                    member=obj,
                    instance=obj,
                )
            ]
            + [
                self._instantiate(
                    forms.modelform_factory(Membership, exclude=["member"]),
                    member=obj,
                    instance=m,
                    prefix=m.id,
                )
                for m in obj.memberships.all()
            ]
            + [
                self._instantiate(
                    membership_create_form,
                    member=obj,
                    profile_class=Membership,
                    empty=True,
                )
            ]
            + [
                self._instantiate(
                    forms.modelform_factory(
                        profile_class,
                        fields=[
                            f.name
                            for f in profile_class._meta.fields
                            if f.name not in ["id", "member"]
                        ],
                    ),
                    member=obj,
                    profile_class=profile_class,
                )
                for profile_class in obj.profile_classes
            ]
        )

    def get_context_data(self, *args, **kwargs):
        context = super().get_context_data(*args, **kwargs)
        context["forms"] = self.get_forms()
        context["change_proposals"] = self.get_object().change_proposals.all()
        return context

    def handle_proposal(self, request):
        """Accept, reject or close a single member change proposal. Returns
        True if a proposal action was handled (and the caller should
        redirect)."""
        member = self.get_object()
        for key in request.POST:
            if key.startswith(("accept_", "reject_", "done_")):
                action, _sep, raw_id = key.partition("_")
                # Locked, so that a change by the member cannot slip in
                # between the comparison below and closing the proposal.
                proposal = (
                    member.change_proposals.select_for_update()
                    .filter(pk=raw_id)
                    .first()
                )
                if proposal is None:
                    return True
                field = proposal.get_field()
                # Proposals for a computed field (the name) are carried out by
                # hand. They are closed only if they still say what the page
                # showed, and their logs hold no names.
                computed = field is not None and field.read_only
                if computed and action in ("reject", "done"):
                    shown = request.POST.get(f"value_{proposal.pk}", "")
                    if _normalize_newlines(shown) != _normalize_newlines(
                        proposal.new_value or ""
                    ):
                        messages.warning(
                            request,
                            _(
                                "The proposal was changed in the meantime. "
                                "Please check it again."
                            ),
                        )
                        return True
                if action == "accept":
                    self.accept_proposal(member, proposal)
                elif action == "done":
                    if computed:
                        member.log(
                            self, ".data.proposal.completed", field=proposal.field_id
                        )
                        proposal.delete()
                        messages.success(request, _("The proposal was marked as done."))
                elif computed:
                    member.log(self, ".data.proposal.rejected", field=proposal.field_id)
                    proposal.delete()
                    messages.success(request, _("The proposed change was rejected."))
                else:
                    member.log(
                        self,
                        ".data.proposal.rejected",
                        field=proposal.field_id,
                        value=proposal.new_value,
                    )
                    proposal.delete()
                    messages.success(request, _("The proposed change was rejected."))
                return True
        return False

    def accept_proposal(self, member, proposal):
        if proposal.field_id == PGP_REGISTRATION_FIELD:
            try:
                fingerprint = normalize_fingerprint(proposal.new_value)
            except ValueError:
                messages.error(
                    self.request,
                    _("The proposed PGP fingerprint is invalid and was not applied."),
                )
                return
            key = import_member_key(member, fingerprint, PGPKeySource.KEYSERVER)
            member.log(
                self,
                ".data.proposal.accepted",
                field=proposal.field_id,
                value=key.fingerprint,
                status=key.status,
            )
            proposal.delete()
            messages.success(self.request, _("The proposed change was applied."))
            return

        field = member.get_fields().get(proposal.field_id)
        if field is None:
            proposal.delete()
            messages.error(
                self.request,
                _("The proposed field no longer exists and was discarded."),
            )
            return
        if field.read_only:
            messages.error(
                self.request,
                _(
                    "This proposal cannot be applied automatically. Change the "
                    "name fields by hand and then mark the proposal as done."
                ),
            )
            return
        model_field = model_field_for(member, field)
        try:
            value = model_field.formfield(required=False).clean(proposal.new_value)
        except ValidationError:
            messages.error(
                self.request,
                _("The proposed value for %(field)s is invalid and was not applied.")
                % {"field": field.name},
            )
            return
        field.setter(member, value)
        member.log(
            self,
            ".data.proposal.accepted",
            field=proposal.field_id,
            value=proposal.new_value,
        )
        proposal.delete()
        messages.success(self.request, _("The proposed change was applied."))

    @transaction.atomic
    def post(self, *args, **kwargs):
        if self.handle_proposal(self.request):
            return redirect(reverse("office:members.data", kwargs=self.kwargs))
        any_changed = False
        old_name = self.get_object().name
        form_list = self.get_forms()
        for form in form_list:
            if not form.is_valid():
                return self.get(self.request)
        for form in form_list:
            if form.has_changed():
                if not getattr(form.instance, "member", False):
                    form.instance.member = self.get_object()
                any_changed = True
                form.save()
        if any_changed:
            member = self.get_object()
            member.log(self, ".updated")
            messages.success(self.request, _("Your changes have been saved."))
            warn_about_short_names(self.request, member, old_name)
            update_member.send_robust(sender=self.request, form_list=form_list)
        return redirect(reverse("office:members.data", kwargs=self.kwargs))


def _normalize_newlines(text):
    # Browsers submit line breaks of form values as CRLF.
    return text.replace("\r\n", "\n")


def warn_about_short_names(request, member, old_name):
    """Ask to check the sort name and the name for direct address after the
    name really changed. They may have been entered by hand, so they are
    never changed here."""
    if member.name != old_name and (member.order_name or member.direct_address_name):
        messages.warning(
            request,
            _(
                "The name has changed. Please check the sort name and the name "
                "for direct address."
            ),
        )


class MemberNameView(MemberView):
    """Replaces the previous name of a member by name fields, after a preview.

    Nothing is saved before the preview is confirmed. The confirmation is
    checked against the record as it is then: if its previous name or its
    contact type changed since the page was shown, nothing is saved."""

    template_name = "office/member/name.html"

    def data_url(self):
        return reverse("office:members.data", kwargs={"pk": self.kwargs["pk"]})

    def already_converted(self):
        messages.info(self.request, _("The name of this member is already converted."))
        return redirect(self.data_url())

    def render_form(self, form, preview=False):
        self.object = self.get_object()
        context = self.get_context_data(form=form, preview=preview)
        return self.render_to_response(context)

    def get(self, request, *args, **kwargs):
        member = self.get_object()
        if not member.has_legacy_name:
            return self.already_converted()
        return self.render_form(MemberNameTakeoverForm(member=member))

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        member = Member.all_objects.select_for_update().get(pk=self.kwargs["pk"])
        if not member.has_legacy_name:
            return self.already_converted()
        form = MemberNameTakeoverForm(data=request.POST, member=member)
        if not form.is_valid():
            return self.render_form(form)
        if (
            form.cleaned_data["previous_name"] != member.legacy_name
            or form.cleaned_data["previous_contact_type"] != member.member_contact_type
        ):
            messages.warning(
                request,
                _(
                    "The member was changed in the meantime. Please check the "
                    "preview again."
                ),
            )
            data = request.POST.copy()
            data["previous_name"] = member.legacy_name
            data["previous_contact_type"] = member.member_contact_type
            form = MemberNameTakeoverForm(data=data, member=member)
            return self.render_form(form, preview=form.is_valid())
        if "edit" in request.POST:
            return self.render_form(form)
        if "confirm" not in request.POST:
            return self.render_form(form, preview=True)

        old_name = member.name
        for field, value in form.changes.items():
            setattr(member, field, value)
        member.save()
        member.log(self, ".updated")
        messages.success(request, _("The name was converted."))
        warn_about_short_names(request, member, old_name)
        return redirect(self.data_url())


class MemberPGPView(MemberView):
    template_name = "office/member/pgp.html"

    def get_context_data(self, *args, **kwargs):
        fingerprint_form = kwargs.pop("fingerprint_form", None)
        upload_form = kwargs.pop("upload_form", None)
        context = super().get_context_data(*args, **kwargs)
        member = self.get_member()
        context["pgp_keys"] = member.pgp_keys.all()
        context["fingerprint_form"] = fingerprint_form or MemberPGPFingerprintForm(
            prefix="fingerprint"
        )
        context["upload_form"] = upload_form or MemberPGPKeyUploadForm(prefix="upload")
        return context

    def render_invalid_form(self, **kwargs):
        self.object = self.get_object()
        return self.render_to_response(self.get_context_data(**kwargs))

    def get_pgp_key(self, member, key_pk):
        try:
            return MemberPGPKey.objects.get(member=member, pk=key_pk)
        except (MemberPGPKey.DoesNotExist, ValueError):
            messages.error(self.request, _("The PGP key could not be found."))
            return None

    @transaction.atomic
    def post(self, *args, **kwargs):
        member = self.get_member()
        if "deactivate_key" in self.request.POST:
            key = self.get_pgp_key(member, self.request.POST["deactivate_key"])
            if key is None:
                return redirect(reverse("office:members.pgp", kwargs=self.kwargs))
            key.is_active = False
            key.save(update_fields=["is_active"])
            key.log(self, ".deactivated", fingerprint=key.fingerprint)
            messages.success(self.request, _("The PGP key was deactivated."))
            return redirect(reverse("office:members.pgp", kwargs=self.kwargs))
        elif "delete_key" in self.request.POST:
            key = self.get_pgp_key(member, self.request.POST["delete_key"])
            if key is None:
                return redirect(reverse("office:members.pgp", kwargs=self.kwargs))
            fingerprint = key.fingerprint
            key.log(self, ".deleted", fingerprint=fingerprint, status=key.status)
            key.delete()
            messages.success(self.request, _("The PGP key was deleted."))
            return redirect(reverse("office:members.pgp", kwargs=self.kwargs))
        elif "submit_fingerprint" in self.request.POST:
            form = MemberPGPFingerprintForm(self.request.POST, prefix="fingerprint")
            if form.is_valid():
                key = import_member_key(
                    member,
                    form.cleaned_data["fingerprint"],
                    PGPKeySource.KEYSERVER,
                )
                key.log(
                    self, ".imported", fingerprint=key.fingerprint, status=key.status
                )
                messages.success(self.request, _("The PGP key import was queued."))
                return redirect(reverse("office:members.pgp", kwargs=self.kwargs))
            return self.render_invalid_form(fingerprint_form=form)
        else:
            form = MemberPGPKeyUploadForm(self.request.POST, prefix="upload")
            if form.is_valid():
                key = form.save(commit=False)
                key.member = member
                key.save()
                key.log(
                    self, ".uploaded", fingerprint=key.fingerprint, status=key.status
                )
                messages.success(self.request, _("The PGP public key was saved."))
                return redirect(reverse("office:members.pgp", kwargs=self.kwargs))
            return self.render_invalid_form(upload_form=form)


class MemberFinanceView(MemberView):
    template_name = "office/member/finance.html"
    paginate_by = 50

    def get_bookings(self):
        account_list = [SpecialAccounts.donations, SpecialAccounts.fees_receivable]
        member = self.get_member()
        bookings = (
            Booking.objects.with_transaction_data()
            .filter(
                Q(debit_account__in=account_list) | Q(credit_account__in=account_list),
                member=member,
                transaction__value_datetime__lte=now(),
            )
            .order_by(
                "-transaction__value_datetime",
                "-booking_datetime",
                "-transaction__booking_datetime",
            )
        )
        if not member.balances.exists():
            return bookings
        result = []
        balances = list(member.balances.order_by("-start"))
        current_balance = balances.pop(0)
        current_balance.bookings = []
        for booking in bookings:
            while (
                current_balance
                and booking.transaction.value_datetime < current_balance.start
            ):
                result.append(current_balance)
                current_balance = balances.pop(0) if balances else None
                if current_balance:
                    current_balance.bookings = []
            if not current_balance:
                result.append(booking)
            elif booking.transaction.value_datetime > current_balance.end:
                result.append(booking)
            else:
                current_balance.bookings.append(booking)
        return result

    def get_context_data(self, *args, **kwargs):
        context = super().get_context_data(*args, **kwargs)
        context["member"] = self.get_member()
        context["bookings"] = self.get_bookings()
        return context


class MemberDocumentsView(MemberView, FormView):
    template_name = "office/member/documents.html"
    paginate_by = 50
    form_class = DocumentUploadForm

    def post(self, *args, **kwargs):
        self.object = self.get_object()
        return super().post(*args, **kwargs)

    def get_context_data(self, *args, **kwargs):
        context = super().get_context_data(*args, **kwargs)
        context["member"] = self.get_member()
        return context

    def get_form(self):
        form = super().get_form()
        return form

    def get_success_url(self):
        return reverse("office:members.documents", kwargs={"pk": self.get_member().pk})

    @transaction.atomic
    def form_valid(self, form):
        self.form = form
        member = self.get_member()

        form.instance.member = member
        form.save()
        member.log(
            self,
            ".document.created",
            document=form.instance,
            content_hash=form.instance.content_hash,
        )

        return super().form_valid(form)


class MemberAccountAdjustmentForm(forms.Form):
    form_title = _("Adjust member account balance")

    date = forms.DateField(initial=lambda: now().date())
    adjustment_reason = forms.ChoiceField(
        choices=[("initial", _("Initial balance")), ("waiver", _("Fees waived"))]
    )
    adjustment_memo = forms.CharField(required=False)
    adjustment_type = forms.ChoiceField(
        widget=forms.RadioSelect,
        choices=[
            ("relative", _("Relative (Add or subtract amount to/from balance)")),
            ("absolute", _("Absolute (Balance should be)")),
        ],
        initial="relative",
    )
    amount = forms.DecimalField(initial=Decimal("0.00"), decimal_places=2)

    date.widget.attrs.update({"class": "datepicker"})


class MultipleFormsMixin:
    def get_operations(self):
        raise NotImplementedError

    def get_redirect_url(self):
        """Return the URL to redirect to after a POST, unless a callback
        returned a response of its own."""
        raise NotImplementedError

    def mangle_button(self, name, prefix):
        return f"submit_{prefix}_{name}"

    def get_forms(self):
        """Instantiate forms, return a list of tuples like get_operations(),
        but with Form objects and expanded prefix values."""
        retval = []

        for prefix, title, form_class, buttons, callback in self.get_operations():
            retval.append(
                (
                    prefix,
                    title,
                    form_class(
                        prefix=prefix,
                        data=(
                            self.request.POST if self.request.method == "POST" else None
                        ),
                    ),
                    buttons,
                    callback,
                )
            )

        return retval

    def get_context_data(self, *args, **kwargs):
        context = super().get_context_data(*args, **kwargs)
        context["forms"] = self.get_forms()
        return context

    def post(self, *args, **kwargs):
        retval = None

        for prefix, _title, form, buttons, callback in self.get_forms():
            active_buttons = [
                name
                for name in buttons
                if self.mangle_button(name, prefix) in self.request.POST
            ]
            if active_buttons:
                if form.is_valid():
                    retval = callback(form, active_buttons) or retval

        if retval:
            return retval

        return redirect(self.get_redirect_url())


class MemberOperationsView(MultipleFormsMixin, MemberView):
    template_name = "office/member/operations.html"
    membership_form_class = forms.modelform_factory(
        Membership, fields=["start", "end", "interval", "amount"]
    )

    def get_operations(self):
        """Return a list of tuples. Each one:

        + internal name/prefix of the form + Title of the form + A
        callable returning a Form instance + (Ordered)Dict of submit
        buttons {button_name: button_text} + Callback function for
        successful submit of the form
        """
        member = self.get_object()
        now_ = now()

        retval = []

        # Add Leave forms for all current memberships
        def _create_ms_leave_form(*args, **kwargs):
            f = self.membership_form_class(instance=ms, *args, **kwargs)
            f.fields["start"].disabled = True
            f.fields["interval"].disabled = True
            f.fields["amount"].disabled = True
            f.fields["end"].required = True
            f.fields["end"].widget.attrs["class"] = "datepicker"
            return f

        for ms in member.memberships.all().order_by("-start"):
            if ms.start <= now_.date() and (not ms.end or ms.end > now_.date()):
                retval.append(
                    (
                        f"ms_{ms.pk}_leave",
                        _("End membership"),
                        _create_ms_leave_form,
                        {"end": _("End membership")},
                        lambda *args, **kwargs: self.end_membership(
                            ms, *args, **kwargs  # noqa
                        ),
                    )
                )

        # Add account adjustment form
        retval.append(
            (
                "member_account_adjustment",
                _("Adjust member account balance"),
                MemberAccountAdjustmentForm,
                {"adjust": _("Adjust balance")},
                self.adjust_balance,
            )
        )

        # Create the welcome mail again, under the same condition as when
        # adding a member: no welcome template, no welcome mail.
        if (
            member.membership_type == MemberTypes.MEMBER
            and Configuration.get_solo().welcome_member_template
        ):
            retval.append(
                (
                    "member_welcome_email",
                    _("Welcome mail"),
                    forms.Form,
                    {"create": _("Create welcome mail")},
                    self.create_welcome_email,
                )
            )

        return retval

    def get_redirect_url(self):
        return reverse("office:members.operations", kwargs={"pk": self.get_object().pk})

    @transaction.atomic
    def adjust_balance(self, form, active_buttons):
        memo = (
            form.cleaned_data["adjustment_memo"]
            or dict(form.fields["adjustment_reason"].choices).get(
                form.cleaned_data["adjustment_reason"], None
            )
            or _("Account adjustment")
        )

        member = self.get_member()

        if form.cleaned_data["adjustment_type"] == "relative":
            amount = form.cleaned_data["amount"]
        else:
            old_balance = member._calc_balance(
                form.cleaned_data["date"], form.cleaned_data["date"]
            )
            amount = old_balance - form.cleaned_data["amount"]

        amount_, from_, to_ = None, None, None

        if form.cleaned_data["adjustment_reason"] == "initial":
            amount_, from_, to_ = (
                amount,
                SpecialAccounts.opening_balance,
                SpecialAccounts.fees_receivable,
            )
        elif form.cleaned_data["adjustment_reason"] == "waiver":
            if amount < 0:
                amount_, from_, to_ = (
                    -amount,
                    SpecialAccounts.fees_receivable,
                    SpecialAccounts.lost_income,
                )
            elif amount > 0:
                messages.error(
                    self.request,
                    _(
                        "Fee waiving needs to decrease debts. Use a negative value in relative mode, or a value higher than the current one in absolute mode."
                    ),
                )
                return

        balance_changed = member.adjust_balance(
            self, memo, amount_, from_, to_, form.cleaned_data["date"]
        )

        if balance_changed:
            balance = member.balance

            if form.cleaned_data["adjustment_reason"] == "initial":
                member.log(self, ".finance.initial_balance", balance=balance)
            elif form.cleaned_data["adjustment_reason"] == "waiver":
                member.log(self, ".finance.fees_waived", amount=amount)
            else:
                member.log(
                    self, ".finance.account_adjusted", balance=balance, amount=amount
                )

            messages.success(
                self.request,
                _(
                    "Membership account adjusted by {amount}, current balance is {balance}"
                ).format(amount=amount, balance=balance),
            )

    @transaction.atomic
    def end_membership(self, ms, form, active_buttons):
        if form.instance.end:
            if not getattr(form.instance, "member", False):
                form.instance.member = self.get_object()

            form.save()
            form.instance.log(self, ".ended")
            messages.success(
                self.request,
                _(
                    "The membership has been terminated. Please check the outbox for the notifications."
                ),
            )

            form.instance.member.update_liabilites()

            responses = leave_member.send_robust(sender=form.instance)
            for _receiver, response in responses:
                if isinstance(response, Exception):
                    messages.warning(
                        self.request,
                        _("Some post processing steps could not be completed: ")
                        + str(response),
                    )

            config = Configuration.get_solo()
            if config.leave_member_template:
                context = {
                    "name": config.name,
                    "contact": config.mail_from,
                    "number": form.instance.member.number,
                    "member_name": form.instance.member.name,
                    "end": form.instance.end,
                }
                responses = [
                    r[1]
                    for r in leave_member_mail_information.send_robust(
                        sender=form.instance
                    )
                    if r
                ]
                context["additional_information"] = "\n".join(responses).strip()
                config.leave_member_template.to_mail(
                    member=form.instance.member, context=context
                )
            if config.leave_office_template:
                context = {
                    "member_name": form.instance.member.name,
                    "end": form.instance.end,
                }
                responses = [
                    r[1]
                    for r in leave_member_office_mail_information.send_robust(
                        sender=form.instance
                    )
                    if r
                ]
                context["additional_information"] = "\n".join(responses).strip()
                config.leave_office_template.to_mail(
                    email=config.backoffice_mail, context=context
                )

    @transaction.atomic
    def create_welcome_email(self, form, active_buttons):
        member = self.get_member()
        try:
            validate_email(member.email or "")
        except ValidationError:
            messages.error(
                self.request,
                _(
                    "This member has no valid email address, so no welcome mail was created."
                ),
            )
            return
        try:
            mail = member.welcome_email
        except SendMailException as e:
            messages.error(self.request, str(e))
            return
        mail.save()
        member.log(self, ".welcome_email_created")
        messages.success(
            self.request,
            _("A welcome mail with the current member data was placed in the outbox."),
        )


class MemberListTypeaheadView(View):
    def dispatch(self, request, *args, **kwargs):
        search = request.GET.get("search")
        if not search or len(search) < 2:
            return JsonResponse({"count": 0, "results": []})

        queryset = Member.objects.filter(Member.get_query_for_search(search))
        return JsonResponse(
            {
                "count": len(queryset),
                "results": [
                    {
                        "id": member.pk,
                        "nick": member.profile_profile.nick,
                        "name": member.name,
                    }
                    for member in queryset
                ],
            }
        )


class MemberRecordDisclosureView(MemberView):
    template_name = "office/member/data_disclosure.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["mail"] = self.get_member().record_disclosure_email
        return ctx

    def post(self, request, *args, **kwargs):
        self.get_member().record_disclosure_email.save()
        self.get_member().log(self, ".disclosure_email_generated")
        messages.success(
            request, _("The email was generated and can be sent in the outbox.")
        )
        return redirect(reverse("office:members.dashboard", kwargs=self.kwargs))


class MemberLogView(MemberView):
    template_name = "office/member/log.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["log_entries"] = self.get_member().log_entries()
        return ctx


class MemberMailsView(MemberView):
    template_name = "office/member/mails.html"


class MemberTimelineView(MemberView):
    template_name = "office/member/timeline.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["timeline"] = self.get_timeline()
        return ctx

    def get_timeline(self):
        member = self.get_member()

        entries = sorted_merge(
            get_finance_timeline(member),
            get_mail_timeline(member),
            get_ops_timeline(member),
            get_document_timeline(member),
        )

        return augment_timeline(entries)
