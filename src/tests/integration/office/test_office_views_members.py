import re
import threading
from decimal import Decimal

import pytest
from dateutil.relativedelta import relativedelta
from django.contrib import messages
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import include, path, reverse
from django.utils.timezone import now
from django.utils.translation import gettext_lazy

from byro.common.models import Configuration, LogEntry
from byro.documents.models import Document
from byro.mails.models import (
    EMail,
    MailTemplate,
    MemberPGPKey,
    PGPKeySource,
    PGPKeyStatus,
    RecipientType,
)
from byro.members.models import FeeIntervals, Member, Membership, MemberTypes
from byro.members.timeline import get_document_timeline
from byro.office.views import members as members_views
from byro.public.models import MemberChangeProposal

pytestmark = pytest.mark.usefixtures("configuration")

# URLconf for tests marked with ``pytest.mark.urls(__name__)``: the regular
# byro URLs plus a second, unnamed path to the member list.
urlpatterns = [
    path("members/list-alias", members_views.MemberListView.as_view()),
    path("", include("byro.urls")),
]


@pytest.mark.django_db
def test_members_list(member, membership, inactive_member, logged_in_client):
    response = logged_in_client.get(reverse("office:members.list"))
    content = response.content.decode()
    assert response.status_code == 200, content
    assert member.name in content
    assert inactive_member.name not in content


@pytest.mark.django_db
def test_filtered_members_list(member, membership, inactive_member, logged_in_client):
    response = logged_in_client.get(
        reverse("office:members.list") + "?filter=all&q=" + member.name[:4]
    )
    content = response.content.decode()
    assert response.status_code == 200, content
    assert member.name in content
    assert inactive_member.name not in content


@pytest.mark.django_db
def test_inactive_members_list(member, membership, inactive_member, logged_in_client):
    response = logged_in_client.get(reverse("office:members.list") + "?filter=inactive")
    content = response.content.decode()
    assert response.status_code == 200, content
    assert member.name not in content
    assert inactive_member.name in content


@pytest.mark.django_db
def test_all_members_list(member, membership, inactive_member, logged_in_client):
    response = logged_in_client.get(reverse("office:members.list") + "?filter=all")
    content = response.content.decode()
    assert response.status_code == 200, content
    assert member.name in content
    assert inactive_member.name in content


@pytest.fixture
def sortable_members(book_member_fee):
    """Four members whose orders by number, name and balance all differ."""
    anna = Member.objects.create(
        number="10", given_name="Anna", family_name="Zeller", order_name="Zeller"
    )
    bob = Member.objects.create(
        number="2", given_name="Bob", family_name="Adams", order_name="Adams"
    )
    carla = Member.objects.create(
        number=None, given_name="Carla", family_name="Mayer", order_name=""
    )
    dora = Member.objects.create(
        number="1", given_name="Dora", family_name="Berg", order_name=None
    )
    book_member_fee(anna, 50, debit=True)
    book_member_fee(carla, 20)
    book_member_fee(dora, 5, debit=True)
    return anna, bob, carla, dora


def member_list_names(client, query):
    response = client.get(reverse("office:members.list"), query_params=query)
    assert response.status_code == 200, response.content.decode()
    return [m.name for m in response.context["members"]]


NEWEST_FIRST = ["Dora Berg", "Carla Mayer", "Bob Adams", "Anna Zeller"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sort,expected",
    [
        ("number", ["Dora Berg", "Bob Adams", "Anna Zeller", "Carla Mayer"]),
        ("-number", ["Anna Zeller", "Bob Adams", "Dora Berg", "Carla Mayer"]),
        ("name", ["Bob Adams", "Carla Mayer", "Dora Berg", "Anna Zeller"]),
        ("-name", ["Anna Zeller", "Dora Berg", "Carla Mayer", "Bob Adams"]),
        ("balance", ["Anna Zeller", "Dora Berg", "Bob Adams", "Carla Mayer"]),
        ("-balance", ["Carla Mayer", "Bob Adams", "Dora Berg", "Anna Zeller"]),
        ("", NEWEST_FIRST),
        ("email", NEWEST_FIRST),
        ("current_balance", NEWEST_FIRST),
    ],
)
def test_members_list_sorting(sortable_members, logged_in_client, sort, expected):
    assert member_list_names(logged_in_client, {"filter": "all", "sort": sort}) == (
        expected
    )


@pytest.mark.django_db
def test_members_list_sorts_names_ignoring_case(logged_in_client):
    Member.objects.create(given_name="Wim", family_name="Zander", order_name="Zander")
    Member.objects.create(
        given_name="Eva", family_name="van Dijk", order_name="van Dijk"
    )
    Member.objects.create(given_name="Udo", family_name="Abel", order_name="Abel")
    assert member_list_names(logged_in_client, {"filter": "all", "sort": "name"}) == [
        "Udo Abel",
        "Eva van Dijk",
        "Wim Zander",
    ]


@pytest.mark.django_db
def test_members_list_sorts_empty_names_last(logged_in_client):
    Member.objects.create(family_name="", number="1")
    Member.objects.create(family_name="Anna", number="2")
    for sort in ("name", "-name"):
        response = logged_in_client.get(
            reverse("office:members.list"), query_params={"filter": "all", "sort": sort}
        )
        assert [m.number for m in response.context["members"]] == ["2", "1"]


@pytest.mark.django_db
def test_members_list_sorts_empty_numbers_last(logged_in_client):
    Member.objects.create(number="", family_name="Empty")
    Member.objects.create(number="3", family_name="Three")
    Member.objects.create(number=None, family_name="Missing")
    for sort in ("number", "-number"):
        assert member_list_names(logged_in_client, {"filter": "all", "sort": sort}) == [
            "Three",
            "Empty",
            "Missing",
        ]


@pytest.mark.django_db
def test_members_list_keeps_sort_across_pages(
    sortable_members, logged_in_client, monkeypatch
):
    monkeypatch.setattr(members_views.MemberListView, "paginate_by", 2)
    response = logged_in_client.get(
        reverse("office:members.list"),
        query_params={"filter": "all", "sort": "number", "page": "2"},
    )
    content = response.content.decode()
    assert response.status_code == 200, content
    assert [m.name for m in response.context["members"]] == [
        "Anna Zeller",
        "Carla Mayer",
    ]
    assert 'href="?filter=all&amp;sort=number&amp;page=1"' in content
    assert 'href="?filter=all&amp;sort=-number"' in content


@pytest.mark.django_db
def test_members_list_sorts_members_with_negative_balance(
    sortable_members, logged_in_client
):
    query = {"filter": "negbalance"}
    assert member_list_names(logged_in_client, {**query, "sort": "balance"}) == [
        "Anna Zeller",
        "Dora Berg",
    ]
    assert member_list_names(logged_in_client, {**query, "sort": "-balance"}) == [
        "Dora Berg",
        "Anna Zeller",
    ]


@pytest.mark.django_db
def test_members_list_sort_links_keep_filter_and_search(
    sortable_members, logged_in_client
):
    response = logged_in_client.get(
        reverse("office:members.list"),
        query_params={"filter": "all", "q": "Bob", "sort": "name", "page": "1"},
    )
    content = response.content.decode()
    assert response.status_code == 200, content
    assert 'href="?filter=all&amp;q=Bob&amp;sort=-name"' in content
    assert 'href="?filter=all&amp;q=Bob&amp;sort=number"' in content
    assert 'href="?filter=all&amp;q=Bob&amp;sort=balance"' in content
    assert content.count("aria-sort=") == 1
    assert 'aria-sort="ascending"' in content
    assert '<input type="hidden" name="sort" value="name">' in content
    assert 'value="Bob"' in content


@pytest.mark.django_db
def test_members_list_shows_balances_with_two_decimal_places(
    logged_in_client, book_member_fee
):
    book_member_fee(
        Member.objects.create(given_name="Pays", family_name="Cents"), Decimal("12.50")
    )
    owes = Member.objects.create(given_name="Owes", family_name="Money")
    book_member_fee(owes, 30)
    book_member_fee(owes, 35, debit=True)
    Member.objects.create(given_name="No", family_name="Bookings")

    response = logged_in_client.get(
        reverse("office:members.list"), query_params={"filter": "all"}
    )

    balances = re.findall(
        r"<td>\s*<span[^>]*>\s*(\S+)\s*</span>\s*</td>", response.content.decode()
    )
    assert balances == ["0.00", "-5.00", "12.50"]


@pytest.mark.django_db
def test_members_list_counts_paid_up_cents_as_zero(logged_in_client, book_member_fee):
    """1.10 + 1.10 + 1.10 - 3.30 leaves a float rest on SQLite."""
    paid_up = Member.objects.create(given_name="Paid", family_name="Up")
    for _ in range(3):
        book_member_fee(paid_up, Decimal("1.10"), debit=True)
    book_member_fee(paid_up, Decimal("3.30"))
    owes_a_cent = Member.objects.create(given_name="Owes A", family_name="Cent")
    book_member_fee(owes_a_cent, Decimal("0.01"), debit=True)

    response = logged_in_client.get(
        reverse("office:members.list"), query_params={"filter": "all"}
    )
    balances = {m.name: m.current_balance for m in response.context["members"]}

    assert balances == {"Paid Up": 0, "Owes A Cent": Decimal("-0.01")}
    assert member_list_names(logged_in_client, {"filter": "negbalance"}) == [
        "Owes A Cent"
    ]


@pytest.mark.django_db
@pytest.mark.parametrize("_filter", ["active", "pending", "negbalance"])
def test_members_queryset_balance_with_joined_relations(
    member, membership, book_member_fee, _filter
):
    Membership.objects.create(
        member=member,
        start=membership.start,
        amount=10,
        interval=FeeIntervals.MONTHLY,
    )
    MemberChangeProposal.objects.create(
        member=member, field_id="member__name", new_value="Jo"
    )
    MemberChangeProposal.objects.create(
        member=member, field_id="member__email", new_value="jo@example.org"
    )
    book_member_fee(member, 20, debit=True)
    book_member_fee(member, 5)

    members = list(
        members_views.MemberListMixin().get_members_queryset(_filter=_filter)
    )

    assert [m.pk for m in members] == [member.pk]
    assert members[0].current_balance == member.balance == Decimal("-15")


@pytest.fixture
def balance_refresh(monkeypatch):
    started = threading.Event()
    monkeypatch.setattr(members_views, "_run_balance_refresh", started.set)
    yield started
    cache.delete(members_views._BALANCE_REFRESH_LOCK)


@pytest.mark.django_db
def test_members_list_post_starts_balance_refresh(logged_in_client, balance_refresh):
    response = logged_in_client.post(
        reverse("office:members.list"),
        query_params={"filter": "all", "next": "https://evil.example/"},
    )
    assert response.status_code == 302
    assert response["Location"] == reverse("office:members.list")
    assert balance_refresh.wait(timeout=5)
    assert [str(message) for message in get_messages(response.wsgi_request)] == [
        "Balance refresh has been started in the background."
    ]


@pytest.mark.django_db
@pytest.mark.urls(__name__)
def test_members_list_post_redirects_to_named_route_from_other_path(
    logged_in_client, balance_refresh
):
    response = logged_in_client.post("/members/list-alias")
    assert response.status_code == 302
    assert response["Location"] == reverse("office:members.list")
    assert response["Location"] == "/members/list"


@pytest.mark.django_db
def test_members_list_post_while_balance_refresh_is_running(
    logged_in_client, balance_refresh
):
    cache.add(members_views._BALANCE_REFRESH_LOCK, True)
    response = logged_in_client.post(reverse("office:members.list"))
    assert response.status_code == 302
    assert response["Location"] == reverse("office:members.list")
    assert not balance_refresh.is_set()
    assert [str(message) for message in get_messages(response.wsgi_request)] == [
        "Balance refresh is already running in the background."
    ]


@pytest.mark.django_db
def test_member_view(member, membership, logged_in_client):
    response = logged_in_client.get(
        reverse("office:members.dashboard", kwargs={"pk": member.pk})
    )
    content = response.content.decode()
    assert response.status_code == 200, content
    assert member.name in content


@pytest.mark.django_db
@override_settings(BYRO_PGP_BACKEND="")
def test_member_pgp_keyserver_import_view(member, membership, logged_in_client):
    response = logged_in_client.post(
        reverse("office:members.pgp", kwargs={"pk": member.pk}),
        {
            "fingerprint-fingerprint": "0123456789ABCDEF0123456789ABCDEF01234567",
            "submit_fingerprint": "",
        },
    )

    assert response.status_code == 302
    key = member.pgp_keys.get()
    assert key.source == PGPKeySource.KEYSERVER
    assert key.status == PGPKeyStatus.PENDING


@pytest.mark.django_db
@pytest.mark.parametrize(
    "data, form_name",
    [
        (
            {
                "fingerprint-fingerprint": "not a fingerprint",
                "submit_fingerprint": "",
            },
            "fingerprint_form",
        ),
        (
            {
                "upload-fingerprint": "not a fingerprint",
                "upload-public_key": "public key",
                "submit_upload": "",
            },
            "upload_form",
        ),
    ],
)
def test_member_pgp_view_shows_invalid_form_errors(
    member, membership, logged_in_client, data, form_name
):
    response = logged_in_client.post(
        reverse("office:members.pgp", kwargs={"pk": member.pk}), data
    )

    form = response.context[form_name]
    assert response.status_code == 200
    assert form.is_bound
    assert form.errors
    assert form["fingerprint"].value() == "not a fingerprint"


@pytest.mark.django_db
def test_member_pgp_key_delete_view(member, membership, logged_in_client):
    key = MemberPGPKey.objects.create(
        member=member,
        fingerprint="0123456789ABCDEF0123456789ABCDEF01234567",
        status=PGPKeyStatus.VALID,
    )

    response = logged_in_client.post(
        reverse("office:members.pgp", kwargs={"pk": member.pk}),
        {"delete_key": str(key.pk)},
    )

    assert response.status_code == 302
    assert not member.pgp_keys.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action, key_pk", [("deactivate_key", "not-a-key-id"), ("delete_key", "999999")]
)
def test_member_pgp_key_actions_handle_invalid_key_ids(
    member, membership, logged_in_client, action, key_pk
):
    response = logged_in_client.post(
        reverse("office:members.pgp", kwargs={"pk": member.pk}), {action: key_pk}
    )

    assert response.status_code == 302
    assert not member.pgp_keys.exists()


@pytest.mark.django_db
def test_member_pgp_key_actions_do_not_modify_another_members_key(
    member, membership, inactive_member, logged_in_client
):
    key = MemberPGPKey.objects.create(
        member=inactive_member,
        fingerprint="0123456789ABCDEF0123456789ABCDEF01234567",
        status=PGPKeyStatus.VALID,
    )

    response = logged_in_client.post(
        reverse("office:members.pgp", kwargs={"pk": member.pk}),
        {"delete_key": str(key.pk)},
    )

    assert response.status_code == 302
    assert MemberPGPKey.objects.filter(pk=key.pk).exists()


@pytest.mark.django_db
def test_member_view_different_public_address(
    member, membership, logged_in_client, configuration
):
    configuration.public_base_url = "https://complicated.long.url.example.org"
    configuration.save()
    response = logged_in_client.get(
        reverse("office:members.dashboard", kwargs={"pk": member.pk})
    )
    content = response.content.decode()
    assert response.status_code == 200, content
    assert member.name in content
    assert configuration.public_base_url in content


@pytest.mark.django_db
def test_members_export_list_csv(member, membership, inactive_member, logged_in_client):
    response = logged_in_client.post(
        reverse("office:members.list.export"),
        {
            "member_filter": "all",
            "export_format": "csv",
            "field_list": ["_internal_id", "member__name"],
        },
    )
    content = b"".join(response.streaming_content).decode()
    assert response.status_code == 200, content
    assert response["Content-Type"].startswith("text/csv")
    assert response["Content-Disposition"].startswith("attachment; ")
    assert (
        "\r\n{},{}\r\n{},{}\r\n".format(
            inactive_member.pk, inactive_member.name, member.pk, member.name
        )
        in content
    )


@pytest.mark.django_db
def test_members_export_list_with_negative_balance(sortable_members, logged_in_client):
    anna, _, _, dora = sortable_members
    response = logged_in_client.post(
        reverse("office:members.list.export"),
        {
            "member_filter": "negbalance",
            "export_format": "csv",
            "field_list": ["_internal_id", "member__name"],
        },
    )
    assert response.status_code == 200
    content = b"".join(response.streaming_content).decode()
    assert content.splitlines()[1:] == [
        f"{dora.pk},{dora.name}",
        f"{anna.pk},{anna.name}",
    ]


@pytest.mark.django_db
def test_members_export_list_csv_de(
    member, membership, inactive_member, logged_in_client
):
    response = logged_in_client.post(
        reverse("office:members.list.export"),
        {
            "member_filter": "all",
            "export_format": "csv_de",
            "field_list": ["_internal_id", "member__name"],
        },
    )
    content = b"".join(response.streaming_content).decode()
    assert response.status_code == 200, content
    assert response["Content-Type"].startswith("text/csv")
    assert response["Content-Disposition"].startswith("attachment; ")
    assert (
        "\r\n{};{}\r\n{};{}\r\n".format(
            inactive_member.pk, inactive_member.name, member.pk, member.name
        )
        in content
    )


@pytest.mark.django_db
def test_members_export_list_rejects_unsupported_format(member, logged_in_client):
    response = logged_in_client.post(
        reverse("office:members.list.export"),
        {
            "member_filter": "all",
            "export_format": "xlsx",
            "field_list": ["_internal_id", "member__name"],
        },
    )
    assert response.status_code == 200
    assert "Content-Disposition" not in response
    assert "export_format" in response.context["form"].errors
    assert not LogEntry.objects.filter(action_type="byro.members.export").exists()


@pytest.mark.django_db
def test_members_adjust_account_initial(member, logged_in_client):
    assert member.balance == 0
    response = logged_in_client.post(
        reverse("office:members.operations", kwargs={"pk": member.pk}),
        {
            "member_account_adjustment-date": str(now().date()),
            "member_account_adjustment-adjustment_reason": "initial",
            "member_account_adjustment-adjustment_type": "absolute",
            "member_account_adjustment-amount": "23",
            "submit_member_account_adjustment_adjust": "adjust",
        },
    )
    content = response.content.decode()
    assert response.status_code == 302, content
    assert response["Location"] == reverse(
        "office:members.operations", kwargs={"pk": member.pk}
    )
    assert member.balance == 23


@pytest.mark.django_db
def test_members_adjust_account_waiver(member, logged_in_client):
    assert member.balance == 0
    response = logged_in_client.post(
        reverse("office:members.operations", kwargs={"pk": member.pk}),
        {
            "member_account_adjustment-date": str(now().date()),
            "member_account_adjustment-adjustment_reason": "waiver",
            "member_account_adjustment-adjustment_type": "relative",
            "member_account_adjustment-amount": "-2",
            "submit_member_account_adjustment_adjust": "adjust",
        },
    )
    content = response.content.decode()
    assert response.status_code == 302, content
    assert response["Location"] == reverse(
        "office:members.operations", kwargs={"pk": member.pk}
    )
    assert member.balance == 2


@pytest.mark.django_db
def test_members_end_membership(member, membership, logged_in_client):
    assert member.is_active
    response = logged_in_client.post(
        reverse("office:members.operations", kwargs={"pk": member.pk}),
        {
            f"ms_{membership.pk}_leave-end": (now() + relativedelta(days=-1)).date(),
            f"submit_ms_{membership.pk}_leave_end": "end",
        },
    )
    content = response.content.decode()
    assert response.status_code == 302, content
    assert response["Location"] == reverse(
        "office:members.operations", kwargs={"pk": member.pk}
    )
    member.refresh_from_db()
    assert not member.is_active


@pytest.mark.django_db
def test_members_operations_redirect_ignores_query_string(member, logged_in_client):
    response = logged_in_client.post(
        reverse("office:members.operations", kwargs={"pk": member.pk}),
        query_params={"next": "https://evil.example/"},
    )
    assert response.status_code == 302
    assert response["Location"] == reverse(
        "office:members.operations", kwargs={"pk": member.pk}
    )


WELCOME_MAIL_BUTTON = "submit_member_welcome_email_create"


def create_welcome_mail(client, member):
    return client.post(
        reverse("office:members.operations", kwargs={"pk": member.pk}),
        {WELCOME_MAIL_BUTTON: "create"},
    )


def operations_page(client, member):
    response = client.get(
        reverse("office:members.operations", kwargs={"pk": member.pk})
    )
    assert response.status_code == 200
    return response.content.decode()


def welcome_mail_log_entries(member):
    return member.log_entries().filter(action_type="byro.members.welcome_email_created")


def message_texts(response, level):
    return [
        str(message)
        for message in get_messages(response.wsgi_request)
        if message.level == level
    ]


def assert_no_welcome_mail_created(member):
    assert not EMail.objects.exists()
    assert not welcome_mail_log_entries(member).exists()


@pytest.fixture
def welcome_template():
    config = Configuration.get_solo()
    config.welcome_member_template = MailTemplate.objects.create(
        subject="Welcome {member_name}",
        text="Hello {member_name}, number {number}\n\n{additional_information}",
    )
    config.save()
    return config.welcome_member_template


@pytest.mark.django_db
def test_members_create_welcome_mail_with_current_data(
    member, logged_in_client, user, welcome_template
):
    member.family_name = "Renamed"
    member.number = "42"
    member.save()
    assert WELCOME_MAIL_BUTTON in operations_page(logged_in_client, member)

    response = create_welcome_mail(logged_in_client, member)

    assert response.status_code == 302
    assert response["Location"] == reverse(
        "office:members.operations", kwargs={"pk": member.pk}
    )
    mail = EMail.objects.get()
    assert mail.template == welcome_template
    assert mail.subject == "Welcome Jona Renamed"
    assert mail.text.startswith("Hello Jona Renamed, number 42\n\n")
    assert member.profile_memberpage.get_url() in mail.text
    assert mail.to_type == RecipientType.MEMBER
    assert mail.to == ""
    assert mail.get_member_recipients() == [member]
    assert mail.sent is None
    (entry,) = welcome_mail_log_entries(member)
    assert entry.user == user
    assert message_texts(response, messages.SUCCESS) == [
        "A welcome mail with the current member data was placed in the outbox."
    ]


@pytest.mark.django_db
@pytest.mark.parametrize("email", (None, "", "not-an-email"))
def test_members_create_welcome_mail_needs_a_valid_address(
    member, logged_in_client, welcome_template, email
):
    member.email = email
    member.save()

    response = create_welcome_mail(logged_in_client, member)

    assert response.status_code == 302
    assert_no_welcome_mail_created(member)
    assert message_texts(response, messages.ERROR) == [
        "This member has no valid email address, so no welcome mail was created."
    ]


@pytest.mark.django_db
def test_members_welcome_mail_needs_a_welcome_template(member, logged_in_client):
    config = Configuration.get_solo()
    config.welcome_member_template = None
    config.save()

    assert WELCOME_MAIL_BUTTON not in operations_page(logged_in_client, member)
    response = create_welcome_mail(logged_in_client, member)

    assert response.status_code == 302
    assert_no_welcome_mail_created(member)


@pytest.mark.django_db
def test_members_welcome_mail_is_not_offered_for_external_contacts(
    logged_in_client, welcome_template
):
    contact = Member.all_objects.create(
        email="contact@example.org",
        number="E1",
        given_name="External",
        family_name="Contact",
        membership_type=MemberTypes.EXTERNAL,
    )

    assert WELCOME_MAIL_BUTTON not in operations_page(logged_in_client, contact)
    response = create_welcome_mail(logged_in_client, contact)

    assert response.status_code == 302
    assert_no_welcome_mail_created(contact)


@pytest.mark.django_db
def test_members_create_welcome_mail_with_broken_template(member, logged_in_client):
    config = Configuration.get_solo()
    config.welcome_member_template = MailTemplate.objects.create(
        subject="Welcome", text="Hello {unknown}"
    )
    config.save()

    response = create_welcome_mail(logged_in_client, member)

    assert response.status_code == 302
    assert_no_welcome_mail_created(member)
    (error,) = message_texts(response, messages.ERROR)
    assert "unknown" in error


@pytest.mark.django_db
def test_members_create_welcome_mail_when_plugin_information_fails(
    member, logged_in_client, welcome_template, mail_information_receiver
):
    def broken_receiver(sender, **kwargs):
        raise RuntimeError("plugin is broken")

    mail_information_receiver(broken_receiver)

    response = create_welcome_mail(logged_in_client, member)

    assert response.status_code == 302
    assert_no_welcome_mail_created(member)
    assert message_texts(response, messages.ERROR) == [
        "A plugin could not add its information to the welcome mail: "
        "plugin is broken"
    ]


@pytest.mark.django_db
def test_members_create_welcome_mail_needs_backend_access(
    member, client, create_user, welcome_template
):
    response = create_welcome_mail(client, member)

    assert response.status_code == 302
    assert response.url.startswith(reverse("common:login"))
    assert_no_welcome_mail_created(member)

    client.force_login(create_user("no_backend_access"))
    response = create_welcome_mail(client, member)

    assert response.status_code == 302
    assert response.url.startswith(reverse("common:login"))
    assert_no_welcome_mail_created(member)


@pytest.mark.django_db
def test_members_log_shows_created_welcome_mail(
    member, logged_in_client, welcome_template
):
    create_welcome_mail(logged_in_client, member)

    response = logged_in_client.get(
        reverse("office:members.log", kwargs={"pk": member.pk})
    )

    assert response.status_code == 200
    assert "Welcome mail created" in response.content.decode()


@pytest.mark.django_db
def test_members_mail_history_and_timeline_after_creating_welcome_mail(
    member, logged_in_client, welcome_template
):
    create_welcome_mail(logged_in_client, member)

    response = logged_in_client.get(
        reverse("office:members.mails", kwargs={"pk": member.pk})
    )
    assert response.status_code == 200
    assert f"Welcome {member.name}" in response.content.decode()
    response = logged_in_client.get(
        reverse("office:members.timeline", kwargs={"pk": member.pk})
    )
    assert response.status_code == 200
    timeline = response.content.decode()
    assert "Welcome mail created" in timeline
    assert "byro.members.welcome_email_created" not in timeline


@pytest.mark.django_db
def test_members_create_welcome_mail_takes_lazy_plugin_information(
    member, logged_in_client, welcome_template, mail_information_receiver
):
    mail_information_receiver(lambda sender, **kwargs: gettext_lazy("Lazy line"))

    create_welcome_mail(logged_in_client, member)

    assert "Lazy line" in EMail.objects.get().text


@pytest.mark.django_db
def test_members_welcome_mail_adds_plugin_information_in_the_configured_language(
    member, logged_in_client, welcome_template
):
    config = Configuration.get_solo()
    config.language = "de"
    config.save()

    create_welcome_mail(logged_in_client, member)

    text = EMail.objects.get().text
    url = member.profile_memberpage.get_url()
    assert f"Deine persönliche Mitgliedsseite ist hier: {url}" in text
    assert "Your personal member page" not in text


@pytest.mark.django_db
def test_member_download_and_edit(member, membership, logged_in_client):
    response = logged_in_client.post(
        reverse("office:members.list.export"),
        {
            "field_list": [
                "_internal_id",
                "member__given_name",
                "member__family_name",
                "MemberSepa__iban",
            ],
            "member_filter": "all",
            "export_format": "csv",
        },
    )

    assert response["Content-Type"].startswith("text/csv")

    response_body = b"".join(response.streaming_content)

    assert b",Jona,Than," in response_body

    new_body = response_body.replace(
        b",Than,",
        ",{},{}".format("Fnord!", "DE11520513735120710131").encode("utf-8"),
    )

    new_response = logged_in_client.post(
        reverse("office:members.list.import"),
        {
            "importer": "byro.office.members.import.default_csv",
            "upload_file": SimpleUploadedFile(
                "members.csv", new_body, content_type=response["Content-Type"]
            ),
        },
    )

    assert new_response.status_code == 302

    new_member = Member.objects.filter(pk=member.pk).first()
    assert new_member.name == "Jona Fnord!"
    assert new_member.profile_sepa.iban == "DE11520513735120710131"


def post_member_import(client, body):
    return client.post(
        reverse("office:members.list.import"),
        {
            "importer": "byro.office.members.import.default_csv",
            "upload_file": SimpleUploadedFile(
                "members.csv", body.encode(), content_type="text/csv"
            ),
        },
        query_params={"next": "https://evil.example/"},
    )


@pytest.mark.django_db
def test_member_import_unmapped_column_redirects_to_import(logged_in_client):
    response = post_member_import(logged_in_client, "No such column\r\nvalue\r\n")

    assert response.status_code == 302
    assert response["Location"] == reverse("office:members.list.import")
    assert [str(message) for message in get_messages(response.wsgi_request)] == [
        "Couldn't map input column 'No such column' to field"
    ]


@pytest.mark.django_db
def test_member_import_balance_without_timestamp_redirects_to_import(
    logged_in_client,
):
    fields = Member.get_fields()
    balance = fields["_internal_balance"].name
    timestamp = fields["_internal_last_transaction"].name
    response = post_member_import(
        logged_in_client,
        "{},{}\r\nJane Doe,10\r\n".format(fields["member__family_name"].name, balance),
    )

    assert response.status_code == 302
    assert response["Location"] == reverse("office:members.list.import")
    assert [str(message) for message in get_messages(response.wsgi_request)] == [
        "Either both or none columns has to be given: '{}' and '{}'".format(
            balance, timestamp
        )
    ]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name,search",
    (
        ("Jona Than", "Jona"),
        ('<span id="byro-xss-test">XSS test</span>', "byro-xss-test"),
        (
            "<img src=x onerror=\"document.documentElement.dataset.byroXss='executed'\">",
            "onerror",
        ),
    ),
)
def test_members_typeahead_returns_name_unchanged_as_json(
    member, logged_in_client, name, search
):
    # Markup is valid member data: the endpoint returns it unchanged as JSON and
    # leaves the output encoding to the consumer. This covers the data contract
    # only, not the rendering in office/members.js, which needs a browser.
    member.given_name, member.family_name = None, name
    member.full_clean()
    member.save()

    response = logged_in_client.get(
        reverse("office:members.typeahead"), {"search": search}
    )

    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert response.json() == {
        "count": 1,
        "results": [{"id": member.pk, "nick": None, "name": name}],
    }


def create_document(member, title, date):
    return Document.objects.create(
        document=SimpleUploadedFile("document.txt", b"a document"),
        title=title,
        date=date,
        member=member,
    )


@pytest.mark.parametrize(
    "other_entries",
    (
        pytest.param("membership", id="with-entries-of-another-kind"),
        pytest.param("document", id="with-a-dated-document"),
        pytest.param("both", id="with-both"),
        pytest.param(None, id="alone"),
    ),
)
@pytest.mark.django_db
def test_member_timeline_with_document_without_date(
    member, logged_in_client, other_entries
):
    """A document without a date has no place in a chronology and is left out,
    like an email that was never sent. It must not break the timeline."""
    create_document(member, "Undated letter", None)
    if other_entries in ("membership", "both"):
        member.memberships.create(
            start=now().date(), amount=20, interval=FeeIntervals.MONTHLY
        )
    if other_entries in ("document", "both"):
        create_document(member, "Dated letter", now().date())

    response = logged_in_client.get(
        reverse("office:members.timeline", kwargs={"pk": member.pk})
    )

    assert response.status_code == 200
    content = response.content.decode()
    assert "Undated letter" not in content
    assert ("Dated letter" in content) is (other_entries in ("document", "both"))
    assert ("tl-entry-ops-membership-begin" in content) is (
        other_entries in ("membership", "both")
    )


@pytest.mark.django_db
def test_member_timeline_without_entries(member, logged_in_client):
    response = logged_in_client.get(
        reverse("office:members.timeline", kwargs={"pk": member.pk})
    )

    assert response.status_code == 200
    assert "tl-entry" not in response.content.decode()


@pytest.mark.django_db
def test_member_timeline_lists_only_dated_documents(member):
    create_document(member, "Undated letter", None)
    older = create_document(
        member, "Older letter", now().date() - relativedelta(days=40)
    )
    newer = create_document(member, "Newer letter", now().date())

    entries = list(get_document_timeline(member))

    assert [entry["instance"] for entry in entries] == [newer, older]
    assert [entry["date"] for entry in entries] == [newer.date, older.date]


@pytest.mark.django_db
def test_member_timeline_keeps_documents_without_date_in_the_documents_tab(
    member, logged_in_client
):
    create_document(member, "Undated letter", None)

    response = logged_in_client.get(
        reverse("office:members.documents", kwargs={"pk": member.pk})
    )

    assert response.status_code == 200
    assert "Undated letter" in response.content.decode()
