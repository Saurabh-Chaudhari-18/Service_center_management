"""UPI payment QR codes on invoices."""
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest

from billing.models import InvoiceStatus
from billing.services import InvoiceService
from billing.upi import build_upi_link
from tests.conftest import bh

pytestmark = pytest.mark.django_db


@pytest.fixture
def due_invoice(make_invoice, branch):
    branch.upi_id = 'shop@okbank'
    branch.upi_qr_enabled = True
    branch.save()
    invoice = make_invoice(
        is_finalized=True, total_amount=Decimal('1180.50'), paid_amount=Decimal('180.50'),
    )
    invoice.status = InvoiceStatus.PARTIAL
    invoice.save()
    return invoice


def params(link):
    return {k: v[0] for k, v in parse_qs(urlsplit(link).query).items()}


def test_link_asks_for_the_balance_not_the_total(due_invoice, branch):
    link = build_upi_link(due_invoice)
    assert link.startswith('upi://pay?pa=shop@okbank&')
    assert '+' not in link  # UPI apps show "+" literally instead of a space.
    assert params(link) == {
        'pa': 'shop@okbank', 'pn': branch.name, 'am': '1000.00', 'cu': 'INR',
        'tn': f'Invoice {due_invoice.invoice_number}',
    }


def test_special_characters_in_the_shop_name_do_not_change_the_payment(due_invoice, branch):
    branch.name = 'A & B&am=1 Repairs'
    branch.save()
    due_invoice.refresh_from_db()
    values = parse_qs(urlsplit(build_upi_link(due_invoice)).query)
    assert values['am'] == ['1000.00']
    assert values['pn'] == ['A & B&am=1 Repairs']


def test_branch_without_upi_uses_the_organization(due_invoice, branch, org):
    branch.upi_id = ''
    branch.save()
    org.upi_id = 'head.office@okbank'
    org.save()
    due_invoice.refresh_from_db()
    assert params(build_upi_link(due_invoice))['pa'] == 'head.office@okbank'


@pytest.mark.parametrize('changes', [
    {'is_finalized': False},
    {'status': InvoiceStatus.CANCELLED},
    {'paid_amount': Decimal('1180.50')},
])
def test_no_link_when_nothing_should_be_paid(due_invoice, changes):
    for field, value in changes.items():
        setattr(due_invoice, field, value)
    assert build_upi_link(due_invoice) == ''


@pytest.mark.parametrize('upi_id', ['', 'not-a-upi-id', 'a@b.com'])
def test_no_link_without_a_valid_upi_id(due_invoice, upi_id):
    due_invoice.branch.upi_id = upi_id
    assert build_upi_link(due_invoice) == ''


def test_invoice_api_returns_the_qr(auth_client, due_invoice, branch):
    data = auth_client.get(f'/api/billing/invoices/{due_invoice.pk}/', **bh(branch)).data
    assert data['upi_payment']['link'] == build_upi_link(due_invoice)
    assert data['upi_payment']['qr'].startswith('data:image/svg+xml;base64,')

    due_invoice.paid_amount = due_invoice.total_amount
    due_invoice.save()
    data = auth_client.get(f'/api/billing/invoices/{due_invoice.pk}/', **bh(branch)).data
    assert data['upi_payment'] is None


def test_pdf_builds_with_and_without_the_qr(due_invoice):
    with_qr = InvoiceService.generate_invoice_pdf(due_invoice)
    due_invoice.paid_amount = due_invoice.total_amount
    without_qr = InvoiceService.generate_invoice_pdf(due_invoice)
    assert with_qr.startswith(b'%PDF') and without_qr.startswith(b'%PDF')
    assert len(with_qr) > len(without_qr)


def test_branch_rejects_a_mistyped_upi_id(auth_client, branch):
    url = f'/api/core/branches/{branch.pk}/'
    bad = auth_client.patch(url, {'upi_id': 'shop.okbank'}, format='json', **bh(branch))
    assert bad.status_code == 400
    good = auth_client.patch(url, {'upi_id': ' shop@okbank '}, format='json', **bh(branch))
    assert good.status_code == 200
    assert good.data['upi_id'] == 'shop@okbank'


def test_qr_is_off_until_the_branch_turns_it_on(auth_client, due_invoice, branch, org):
    from core.models import Branch
    assert Branch(organization=org).upi_qr_enabled is False

    url = f'/api/core/branches/{branch.pk}/'
    invoice_url = f'/api/billing/invoices/{due_invoice.pk}/'
    for enabled in (False, True):
        response = auth_client.patch(url, {'upi_qr_enabled': enabled}, format='json', **bh(branch))
        assert response.status_code == 200
        assert response.data['upi_qr_enabled'] is enabled
        payment = auth_client.get(invoice_url, **bh(branch)).data['upi_payment']
        assert bool(payment) is enabled


def test_qr_cannot_be_on_without_a_upi_id(auth_client, branch, org):
    url = f'/api/core/branches/{branch.pk}/'

    def patch(**data):
        return auth_client.patch(url, data, format='json', **bh(branch)).status_code

    assert patch(upi_qr_enabled=True) == 400
    assert patch(upi_qr_enabled=True, upi_id='shop@okbank') == 200
    assert patch(upi_id='') == 400
    assert patch(upi_qr_enabled=False, upi_id='') == 200

    org.upi_id = 'head.office@okbank'
    org.save()
    assert patch(upi_qr_enabled=True) == 200
