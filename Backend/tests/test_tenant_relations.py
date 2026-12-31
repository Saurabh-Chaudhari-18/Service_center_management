"""One business can never use, see or block another business's records."""
import importlib
import inspect
from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import serializers

from core.models import Branch, Organization, Role, User
from core.tenant_relations import TenantModelSerializer, TenantPrimaryKeyRelatedField
from customers.models import Customer, CustomerDocument
from enquiries.models import Enquiry
from gst.models import HSNCode
from inventory.models import InventoryCategory, InventoryItem
from jobs.models import (
    DropdownOption, JobCard, OutsourcedRepair, OutsourceVendor, PartRequest, PickupRequest,
)
from marketing.models import CustomerLedgerEntry
from notifications.models import InternalAlert
from tests.conftest import bh

pytestmark = pytest.mark.django_db
TODAY = str(date.today())


class Shop:
    """A business with one of each record that others might try to use."""

    def __init__(self, name):
        address = dict(address_line1='x', city='Pune', state='Maharashtra', pincode='411001', phone='+919999999990')
        self.org = Organization.objects.create(name=name, legal_name=name, email=f'{name}@t.test', **address)
        self.branch = self.add_branch(name, 'MUM1')
        self.owner = self.user('OWNER')
        self.technician = self.user('TECHNICIAN')
        self.customer = Customer.objects.create(
            branch=self.branch, first_name=f'{name}Customer', last_name='x', mobile='9812345678',
        )
        self.job = JobCard.objects.create(
            branch=self.branch, customer=self.customer, brand='b', model='m',
            customer_complaint='c', received_by=self.owner,
        )
        self.category = InventoryCategory.objects.create(branch=self.branch, name=f'{name}Category')
        self.item = InventoryItem.objects.create(
            branch=self.branch, category=self.category, name=f'{name}Item', sku='1',
            cost_price=1, selling_price=2, quantity=5,
        )
        self.vendor = OutsourceVendor.objects.create(branch=self.branch, name=f'{name}Vendor')
        self.repair = OutsourcedRepair.objects.create(
            branch=self.branch, job=self.job, vendor=self.vendor, reason='r', sent_date=TODAY, sent_by=self.owner,
        )
        self.pickup = PickupRequest.objects.create(
            branch=self.branch, customer=self.customer, pickup_date=TODAY, created_by=self.owner,
        )
        self.enquiry = Enquiry.objects.create(
            branch=self.branch, customer_name='n', customer_mobile='9812345678', created_by=self.owner,
        )
        self.document = CustomerDocument.objects.create(customer=self.customer, document_type='AADHAR', file='x.pdf')
        self.alert = InternalAlert.objects.create(branch=self.branch, alert_type='SYSTEM', message='m')
        self.part_request = PartRequest.objects.create(
            job=self.job, requested_by=self.owner, part_name='p', inventory_item=self.item,
        )
        self.ledger = CustomerLedgerEntry.objects.create(
            branch=self.branch, customer=self.customer, entry_type='DEBIT', amount=1, description='d',
            entry_date=TODAY, running_balance=1, created_by=self.owner,
        )

    def add_branch(self, name, code):
        # Numbers use the first three letters, so these codes all look alike.
        return Branch.objects.create(
            organization=self.org, name=name, code=code, email='b@t.test', phone='+919999999990',
            address_line1='x', city='Pune', state='Maharashtra', pincode='411001', invoice_prefix='INV',
        )

    def user(self, role):
        user = User.objects.create_user(
            email=f'{role}@{self.org.name}.test', password='x', first_name=f'{self.org.name}{role}',
            last_name='x', phone='+919999999990', role=role, organization=self.org,
        )
        user.branches.add(self.branch)
        return user


@pytest.fixture
def mine(role_permissions):
    return Shop('mine')


@pytest.fixture
def theirs(role_permissions):
    return Shop('theirs')


@pytest.fixture
def client(api_client, mine):
    api_client.force_authenticate(mine.owner)
    return api_client


def pdf():
    return SimpleUploadedFile('d.pdf', b'%PDF-1.4', 'application/pdf')


# (method, address, body). {shop} values come from the business being linked to.
LINKS = {
    'job to customer': ('patch', '/api/jobs/{m.job.pk}/', {'customer_id': 'customer'}),
    'pickup to customer': ('patch', '/api/jobs/pickups/{m.pickup.pk}/', {'customer_id': 'customer'}),
    'pickup to job': ('patch', '/api/jobs/pickups/{m.pickup.pk}/', {'job': 'job'}),
    'pickup to technician': ('patch', '/api/jobs/pickups/{m.pickup.pk}/', {'assigned_technician': 'technician'}),
    'new pickup': ('post', '/api/jobs/pickups/', {
        'customer_id': 'customer', 'device_type': '=LAPTOP', 'brand': '=b', 'pickup_address': '=a',
        'pickup_date': f'={TODAY}', 'pickup_time_slot': '=10-12', 'contact_number': '=+919812345678',
        'customer_complaint': '=c', 'branch': 'my branch',
    }),
    'repair to job': ('patch', '/api/jobs/outsourced-repairs/{m.repair.pk}/', {'job': 'job'}),
    'repair to vendor': ('patch', '/api/jobs/outsourced-repairs/{m.repair.pk}/', {'vendor': 'vendor'}),
    'repair to item': ('patch', '/api/jobs/outsourced-repairs/{m.repair.pk}/', {'inventory_item': 'item'}),
    'enquiry to customer': ('patch', '/api/enquiries/{m.enquiry.pk}/', {'customer': 'customer'}),
    'enquiry to job': ('patch', '/api/enquiries/{m.enquiry.pk}/', {'converted_job': 'job'}),
    'enquiry to staff': ('patch', '/api/enquiries/{m.enquiry.pk}/', {'assigned_to': 'technician'}),
    'document to customer': ('patch', '/api/customers/documents/{m.document.pk}/', {'customer': 'customer'}),
    'ledger to customer': ('patch', '/api/customers/ledger/{m.ledger.pk}/', {'customer': 'customer'}),
    'item to category': ('patch', '/api/inventory/items/{m.item.pk}/', {'category': 'category'}),
    'part request to item': ('patch', '/api/jobs/part-requests/{m.part_request.pk}/', {'inventory_item': 'item'}),
    'part request to job': ('patch', '/api/jobs/part-requests/{m.part_request.pk}/', {'job': 'job'}),
    'new part request': ('post', '/api/jobs/{m.job.pk}/request-part/', {
        'inventory_item': 'item', 'part_name': '=p', 'quantity': '=1',
    }),
    'stock used on job': ('post', '/api/inventory/items/{m.item.pk}/deduct-stock/', {
        'job_id': 'job', 'quantity': '=1', 'reason': '=used on a job',
    }),
    'alert to branch': ('patch', '/api/notifications/alerts/{m.alert.pk}/', {'branch': 'branch'}),
}


@pytest.mark.parametrize('name', LINKS)
def test_records_can_only_link_within_the_business(client, mine, theirs, name):
    method, url, body = LINKS[name]

    def send(shop):
        data = {
            key: value[1:] if value.startswith('=') else
            str(mine.branch.pk) if value == 'my branch' else str(getattr(shop, value).pk)
            for key, value in body.items()
        }
        return getattr(client, method)(url.format(m=mine), data, format='json', **bh(mine.branch))

    refused = send(theirs)
    assert refused.status_code == 400, refused.data
    assert 'theirs' not in str(refused.data)
    # The same request with the business's own record still works.
    allowed = send(mine)
    assert allowed.status_code in (200, 201), allowed.data


def test_documents_cannot_be_planted_on_another_business(client, mine, theirs):
    def upload(shop):
        return client.post(
            '/api/customers/documents/',
            {'customer': str(shop.customer.pk), 'document_type': 'AADHAR', 'file': pdf()},
            format='multipart', **bh(mine.branch),
        )
    assert upload(theirs).status_code == 400
    assert upload(mine).status_code == 201


def test_every_serializer_checks_the_records_it_accepts():
    """Fails when a new serializer accepts related records without the check."""
    apps = ('billing', 'core', 'customers', 'enquiries', 'expenses', 'gst', 'inventory',
            'jobs', 'marketing', 'notifications', 'suppliers')
    unchecked = []
    for app in apps:
        for name, cls in vars(importlib.import_module(f'{app}.serializers')).items():
            if not (inspect.isclass(cls) and issubclass(cls, serializers.Serializer)):
                continue
            if cls in (serializers.ModelSerializer, serializers.Serializer, TenantModelSerializer):
                continue
            for field_name, field in cls().fields.items():
                related = getattr(field, 'child_relation', field)
                if isinstance(related, serializers.PrimaryKeyRelatedField) and not field.read_only:
                    if not isinstance(related, TenantPrimaryKeyRelatedField):
                        unchecked.append(f'{name}.{field_name}')
    assert not unchecked


# ── Numbers ─────────────────────────────────────────────────────────────────

def new_job(client, shop, branch=None):
    branch = branch or shop.branch
    customer = Customer.objects.filter(branch=branch).first() or Customer.objects.create(
        branch=branch, first_name='c', last_name='c', mobile='9812345678',
    )
    client.force_authenticate(shop.owner)
    response = client.post('/api/jobs/', {
        'customer_id': str(customer.pk), 'device_type': 'LAPTOP', 'brand': 'b', 'model': 'm',
        'customer_complaint': 'broken',
    }, format='json', **bh(branch))
    assert response.status_code == 201, response.data
    return response.data['job_number']


def new_invoice(client, shop, branch=None):
    client.force_authenticate(shop.owner)
    response = client.post('/api/billing/invoices/', {
        'customer_name': 'c', 'customer_mobile': '9812345678',
        'line_items': [{
            'item_type': 'SERVICE', 'description': 'x', 'quantity': 1, 'unit_price': '100', 'gst_rate': '18',
        }],
    }, format='json', **bh(branch or shop.branch))
    assert response.status_code == 201, response.data
    return response.data['invoice_number']


def test_two_businesses_can_work_on_the_same_day(client, mine, theirs):
    for create in (new_job, new_invoice):
        ours = [create(client, mine) for _ in range(2)]
        others = [create(client, theirs) for _ in range(2)]
        # Each business counts on its own, so numbers reveal nothing about others.
        assert ours == others
        assert len(set(ours)) == 2


def test_branches_of_one_business_never_share_a_number(client, mine):
    second = mine.add_branch('second', 'MUM2')
    for create in (new_job, new_invoice):
        numbers = [create(client, mine, branch) for branch in (mine.branch, second, second, mine.branch)]
        assert len(set(numbers)) == 4


def test_numbers_stay_unique_when_staff_cannot_see_the_other_branch(client, mine):
    second = mine.add_branch('second', 'MUM2')
    first_number = new_invoice(client, mine)
    accountant = User.objects.create_user(
        email='a@mine.test', password='x', first_name='a', last_name='a', phone='+919999999990',
        role=Role.ACCOUNTANT, organization=mine.org,
    )
    accountant.branches.add(second)
    mine.owner = accountant
    assert new_invoice(client, mine, second) != first_number
    # Looking for used numbers must not leave the other branch readable.
    assert client.get('/api/billing/invoices/', **bh(second)).data['count'] == 1


# ── Shared lists ────────────────────────────────────────────────────────────

def test_businesses_cannot_change_shared_lists(client, mine, theirs):
    code = HSNCode.objects.create(code='12345', description='shared')
    option = DropdownOption.objects.create(category='PHYSICAL_CONDITION', label='shared')
    for url in (f'/api/gst/{code.pk}/hsn/', f'/api/jobs/dropdown-options/{option.pk}/'):
        assert client.put(url, {'description': 'x', 'label': 'x', 'category': 'PHYSICAL_CONDITION'}).status_code == 403
        assert client.delete(url).status_code == 403
    code.refresh_from_db()
    assert code.is_active and code.description == 'shared'


def test_own_list_entries_are_private_and_editable(client, mine, theirs):
    body = {'code': '99871', 'description': 'ours'}
    created = client.post('/api/gst/hsn-codes/', body, format='json')
    assert created.status_code == 201
    assert client.post('/api/gst/hsn-codes/', body, format='json').status_code == 400
    option = client.post(
        '/api/jobs/dropdown-options/', {'category': 'PHYSICAL_CONDITION', 'label': 'our label'}, format='json',
    )
    assert option.status_code == 201
    hsn_url = f"/api/gst/{created.data['id']}/hsn/"
    option_url = f"/api/jobs/dropdown-options/{option.data['id']}/"
    assert client.patch(hsn_url, {'description': 'new'}, format='json').status_code == 200

    client.force_authenticate(theirs.owner)
    assert '99871' not in str(client.get('/api/gst/hsn-codes/').data)
    assert 'our label' not in str(client.get('/api/jobs/dropdown-options/').data)
    assert client.delete(hsn_url).status_code == 404
    assert client.delete(option_url).status_code == 404
    # Another business may use the same code for itself.
    assert client.post('/api/gst/hsn-codes/', body, format='json').status_code == 201


def test_super_admin_manages_the_shared_lists(client, make_user):
    client.force_authenticate(make_user(role=Role.SUPER_ADMIN, organization=None))
    created = client.post('/api/gst/hsn-codes/', {'code': '555', 'description': 'd'}, format='json')
    assert created.data['is_shared'] is True
    assert client.delete(f"/api/gst/{created.data['id']}/hsn/").status_code == 204
