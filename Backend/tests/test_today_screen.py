"""The owner's Today screen."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from billing.models import InvoiceStatus, Payment
from core.models import Branch, FeatureSwitch, Role
from jobs.models import JobStatus, JobStatusHistory
from tests.conftest import bh

pytestmark = pytest.mark.django_db
URL = '/api/reports/today/'


@pytest.fixture
def today_on(org):
    FeatureSwitch.objects.create(
        scope='ORGANIZATION', target_id=org.pk, feature='today_screen', enabled=True,
    )


@pytest.fixture
def issued(make_invoice, owner):
    def _make(total, paid=0, **fields):
        invoice = make_invoice(is_finalized=True, total_amount=Decimal(total), paid_amount=Decimal(paid))
        type(invoice).objects.filter(pk=invoice.pk).update(
            **{'status': InvoiceStatus.PENDING, **fields},
        )
        invoice.refresh_from_db()
        return invoice
    return _make


def test_off_by_default(auth_client, branch):
    assert auth_client.get(URL, **bh(branch)).status_code == 403


def test_jobs(auth_client, branch, today_on, make_job, customer, owner):
    today = timezone.localdate()
    late = make_job(customer, estimated_completion_date=today - timedelta(days=3))
    make_job(customer, estimated_completion_date=today)
    make_job(customer, estimated_completion_date=today - timedelta(days=5), status=JobStatus.CANCELLED)
    ready = make_job(
        customer, status=JobStatus.READY_FOR_DELIVERY, estimated_completion_date=today - timedelta(days=9),
    )
    history = JobStatusHistory.objects.create(
        job=ready, from_status=JobStatus.REPAIR_IN_PROGRESS, to_status=JobStatus.READY_FOR_DELIVERY,
        changed_by=owner,
    )
    JobStatusHistory.objects.filter(pk=history.pk).update(created_at=timezone.now() - timedelta(days=8))

    data = auth_client.get(URL, **bh(branch)).data
    assert [(row['id'], row['days']) for row in data['late']['items']] == [(str(late.pk), 3)]
    assert [(row['id'], row['days']) for row in data['waiting']['items']] == [(str(ready.pk), 8)]
    assert data['waiting']['over_week'] == 1


def test_money(auth_client, branch, today_on, issued, owner):
    invoice = issued('1000', '300')
    issued('500', '500')
    issued('700', status=InvoiceStatus.CANCELLED)

    def pay(amount, method, **kwargs):
        Payment.objects.create(
            invoice=invoice, amount=Decimal(amount), payment_method=method, received_by=owner, **kwargs,
        )
    pay('200', 'CASH')
    pay('100', 'UPI')
    pay('50', 'CASH', payment_date=timezone.now() - timedelta(days=2))
    pay('60', 'CHEQUE', is_verified=False)

    data = auth_client.get(URL, **bh(branch)).data
    assert data['money']['received'] == Decimal('300')
    assert {row['name']: row['total'] for row in data['money']['methods']} == {
        'Cash': Decimal('200'), 'UPI': Decimal('100'),
    }
    assert data['owed']['count'] == 1
    assert data['owed']['total'] == Decimal('700') == invoice.balance_due
    today = str(timezone.localdate())
    revenue = auth_client.get('/api/reports/revenue/', {'from_date': today, 'to_date': today}, **bh(branch))
    assert revenue.data['totals']['total_revenue'] == data['money']['received']


def test_other_branches_and_businesses_are_not_shown(auth_client, branch, today_on, make_job, customer):
    make_job(customer, estimated_completion_date=timezone.localdate() - timedelta(days=1))
    empty = Branch.objects.create(
        organization=branch.organization, name='Second', code='SEC', email='s@test.com',
        phone='+919999999997', address_line1='x', city='Pune', state='Maharashtra', pincode='411001',
    )
    assert auth_client.get(URL, **bh(branch)).data['late']['count'] == 1
    assert auth_client.get(URL, **bh(empty)).data['late']['count'] == 0


def test_sections_follow_role_and_other_switches(api_client, make_user, branch, org, today_on):
    api_client.force_authenticate(make_user(role=Role.TECHNICIAN))
    assert api_client.get(URL, **bh(branch)).status_code == 403

    api_client.force_authenticate(make_user(role=Role.ACCOUNTANT))
    data = api_client.get(URL, **bh(branch)).data
    assert data['late'] is None and data['money'] is not None

    for feature in ('inventory', 'expenses'):
        FeatureSwitch.objects.create(
            scope='ORGANIZATION', target_id=org.pk, feature=feature, enabled=False,
        )
    api_client.force_authenticate(make_user(role=Role.OWNER))
    data = api_client.get(URL, **bh(branch)).data
    assert data['low_stock'] is None and data['money']['spent'] is None
