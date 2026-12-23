"""Invoices, stock and the customer ledger must always agree."""
from decimal import Decimal

import pytest

from billing.models import InvoiceLineItem, InvoiceStatus
from marketing.models import CustomerLedgerEntry
from tests.conftest import bh

URL = '/api/billing/invoices/'
pytestmark = pytest.mark.django_db


@pytest.fixture
def call(auth_client, branch):
    def _call(invoice, action, data=None, method='post'):
        path = f'{URL}{invoice.id}/' + (f'{action}/' if action else '')
        response = getattr(auth_client, method)(path, data or {}, format='json', **bh(branch))
        invoice.refresh_from_db()
        return response
    return _call


def _line(invoice, **kwargs):
    defaults = dict(
        item_type='PART', description='Part', quantity=1,
        unit_price=Decimal('100'), gst_rate=Decimal('18'),
    )
    return InvoiceLineItem.objects.create(invoice=invoice, **{**defaults, **kwargs})


def _balance(customer):
    entry = CustomerLedgerEntry.objects.filter(customer=customer).order_by('-created_at').first()
    return entry.running_balance if entry else Decimal('0')


def test_finalized_invoice_cannot_be_changed(call, make_invoice):
    invoice = make_invoice()
    line = _line(invoice)
    call(invoice, 'finalize')

    responses = [
        call(invoice, f'line-items/{line.id}', method='delete'),
        call(invoice, '', {'discount_amount': '50'}, method='patch'),
        call(invoice, 'add-line-item', {
            'item_type': 'SERVICE', 'description': 'x', 'quantity': 1, 'unit_price': '1',
        }),
    ]

    assert [r.status_code for r in responses] == [400, 400, 400]
    assert invoice.total_amount == Decimal('118.00')
    assert invoice.line_items.count() == 1


def test_cancelled_invoice_cannot_be_changed_or_finalized(call, make_invoice):
    invoice = make_invoice()
    line = _line(invoice)
    call(invoice, 'cancel', {'reason': 'Mistake'})

    assert call(invoice, f'line-items/{line.id}', method='delete').status_code == 400
    assert call(invoice, 'finalize').status_code == 400
    assert invoice.status == InvoiceStatus.CANCELLED


def test_cancelling_twice_restores_stock_once(call, make_invoice, make_inventory_item):
    item = make_inventory_item(quantity=10)
    invoice = make_invoice()
    _line(invoice, inventory_item=item, quantity=2)

    assert call(invoice, 'cancel', {'reason': 'a'}).status_code == 200
    assert call(invoice, 'cancel', {'reason': 'b'}).status_code == 400

    item.refresh_from_db()
    assert item.quantity == 12


def test_cancelling_finalized_invoice_clears_customer_debt(call, make_invoice, customer):
    invoice = make_invoice(customer=customer)
    _line(invoice)
    call(invoice, 'finalize')
    assert _balance(customer) == Decimal('118.00')

    assert call(invoice, 'cancel', {'reason': 'Duplicate'}).status_code == 200
    assert _balance(customer) == Decimal('0.00')


@pytest.mark.parametrize('paid, status, balance', [
    ('118', InvoiceStatus.PAID, '0.00'),
    ('18', InvoiceStatus.PARTIAL, '100.00'),
])
def test_payment_before_finalizing(call, make_invoice, customer, paid, status, balance):
    invoice = make_invoice(customer=customer)
    _line(invoice)
    call(invoice, 'record-payment', {'amount': paid, 'payment_method': 'CASH'})

    assert call(invoice, 'finalize').status_code == 200
    assert invoice.status == status
    assert _balance(customer) == Decimal(balance)


def test_early_payment_missing_from_ledger_is_not_charged(call, make_invoice, customer):
    """The customer was linked after paying, so the payment has no ledger row."""
    invoice = make_invoice()
    _line(invoice)
    call(invoice, 'record-payment', {'amount': '18', 'payment_method': 'CASH'})
    invoice.customer = customer
    invoice.save()

    call(invoice, 'finalize')
    assert _balance(customer) == Decimal('100.00')


def test_line_item_stock_round_trip(call, make_invoice, make_inventory_item):
    item = make_inventory_item(quantity=10)
    invoice = make_invoice()
    response = call(invoice, 'add-line-item', {
        'item_type': 'PART', 'description': 'RAM', 'quantity': 2,
        'unit_price': '10', 'gst_rate': '18', 'inventory_item': str(item.id),
    })
    assert response.status_code == 201
    item.refresh_from_db()
    assert item.quantity == 8

    call(invoice, f"line-items/{response.data['id']}", method='delete')
    item.refresh_from_db()
    assert item.quantity == 10


def test_line_item_beyond_stock_is_rejected(call, make_invoice, make_inventory_item):
    item = make_inventory_item(quantity=1)
    invoice = make_invoice()
    response = call(invoice, 'add-line-item', {
        'item_type': 'PART', 'description': 'RAM', 'quantity': 2,
        'unit_price': '10', 'inventory_item': str(item.id),
    })
    assert response.status_code == 400
    assert not invoice.line_items.exists()


def test_swapping_the_part_moves_stock(call, make_invoice, make_inventory_item):
    old, new = make_inventory_item(quantity=8), make_inventory_item(quantity=10)
    invoice = make_invoice()
    line = _line(invoice, inventory_item=old, quantity=2)
    response = call(invoice, '', {'line_items': [{
        'id': str(line.id), 'item_type': 'PART', 'description': 'New part',
        'quantity': 3, 'unit_price': '100', 'inventory_item': str(new.id),
    }]}, method='patch')

    assert response.status_code == 200
    old.refresh_from_db()
    new.refresh_from_db()
    assert (old.quantity, new.quantity) == (10, 7)


def test_total_cannot_drop_below_amount_paid(call, make_invoice):
    invoice = make_invoice()
    line = _line(invoice)
    call(invoice, 'record-payment', {'amount': '118', 'payment_method': 'CASH'})

    assert call(invoice, f'line-items/{line.id}', method='delete').status_code == 400
    assert invoice.line_items.count() == 1
