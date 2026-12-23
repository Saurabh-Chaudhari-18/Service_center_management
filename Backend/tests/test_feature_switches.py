"""Super Admin feature switches."""
import pytest
from django.urls import resolve

from core.features import FEATURES, branch_has_feature, feature_for_path, features_by_branch
from core.models import Branch, FeatureSwitch, Role
from tests.conftest import bh

pytestmark = pytest.mark.django_db
URL = '/api/core/feature-switches/'


def switch(scope, target, feature, enabled):
    FeatureSwitch.objects.update_or_create(
        scope=scope, target_id=target.pk, feature=feature, defaults={'enabled': enabled},
    )


@pytest.fixture
def second_branch(org):
    return Branch.objects.create(
        organization=org, name='Second', code='SEC', email='s@test.com', phone='+919999999997',
        address_line1='x', city='Pune', state='Maharashtra', pincode='411001',
    )


@pytest.fixture
def super_admin(make_user):
    return make_user(role=Role.SUPER_ADMIN, organization=None)


@pytest.mark.parametrize('path, feature', [
    ('/api/reports/today/', 'today_screen'),
    ('/api/jobs/schedule/', 'work_schedule'),
    ('/api/jobs/pickups/', 'pickups'),
    ('/api/jobs/outsource-vendors/', 'outsourcing'),
    ('/api/jobs/outsourced-repairs/', 'outsourcing'),
    ('/api/jobs/0b7c3a52-0f0f-4c39-8d3c-111111111111/outsource/', 'outsourcing'),
    ('/api/enquiries/', 'enquiries'),
    ('/api/inventory/items/', 'inventory'),
    ('/api/inventory/transfers/', 'inventory'),
    ('/api/inventory/purchases/', 'purchases'),
    ('/api/suppliers/', 'purchases'),
    ('/api/expenses/', 'expenses'),
    ('/api/customers/ledger/', 'ledger'),
    ('/api/gst/dashboard/', 'gst'),
    ('/api/reports/export-excel/', 'reports'),
    ('/api/reports/gst-summary/', 'gst'),
    ('/api/notifications/send/', 'customer_messages'),
    ('/api/marketing/reminders/', 'service_reminders'),
    # Always on.
    ('/api/jobs/', None),
    ('/api/customers/', None),
    ('/api/billing/invoices/', None),
    ('/api/reports/revenue/', None),
    ('/api/core/users/me/', None),
])
def test_real_routes_belong_to_the_right_feature(path, feature):
    resolve(path)
    assert feature_for_path(path) == feature


def test_format_suffix_and_similar_names():
    assert feature_for_path('/api/jobs/pickups.json') == 'pickups'
    assert feature_for_path('/api/jobs/pickups-other/') is None


def test_new_screen_starts_off_and_existing_features_stay_on(owner, branch):
    features = features_by_branch(owner, [branch])[str(branch.pk)]
    assert features.pop('today_screen') is False
    assert all(features.values())


def test_most_specific_switch_wins(owner, branch, org):
    def is_on():
        return features_by_branch(owner, [branch])[str(branch.pk)]['expenses']

    switch('ORGANIZATION', org, 'expenses', False)
    assert is_on() is False
    switch('BRANCH', branch, 'expenses', True)
    assert is_on() is True
    switch('USER', owner, 'expenses', False)
    assert is_on() is False


def test_a_feature_needs_the_one_it_depends_on(owner, branch, org):
    switch('ORGANIZATION', org, 'inventory', False)
    switch('USER', owner, 'purchases', True)
    assert features_by_branch(owner, [branch])[str(branch.pk)]['purchases'] is False


def test_switched_off_feature_is_refused_by_the_api(auth_client, branch, org):
    assert auth_client.get('/api/expenses/', **bh(branch)).status_code == 200
    switch('ORGANIZATION', org, 'expenses', False)
    response = auth_client.get('/api/expenses/', **bh(branch))
    assert response.status_code == 403
    assert 'plan' in str(response.data)
    assert auth_client.get('/api/jobs/', **bh(branch)).status_code == 200


def test_real_login_is_checked_too(api_client, owner, branch, org):
    from rest_framework_simplejwt.tokens import AccessToken
    switch('ORGANIZATION', org, 'expenses', False)
    api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(owner)}')
    assert api_client.get('/api/expenses/', **bh(branch)).status_code == 403


def test_naming_another_branch_does_not_get_around_a_switch(auth_client, branch, second_branch):
    switch('BRANCH', second_branch, 'expenses', False)
    get = auth_client.get
    assert get('/api/expenses/', **bh(branch)).status_code == 200
    assert get('/api/expenses/', **bh(second_branch)).status_code == 403
    assert get('/api/expenses/', {'branch': second_branch.pk}, **bh(branch)).status_code == 403
    assert get('/api/expenses/').status_code == 403
    assert auth_client.post(
        '/api/expenses/', {'branch': str(second_branch.pk)}, format='json', **bh(branch),
    ).status_code == 403


def test_one_business_does_not_affect_another(owner, branch):
    from core.models import Organization
    other = Organization.objects.create(
        name='Other', legal_name='Other', email='o@test.com', phone='+919999999996',
        address_line1='x', city='Pune', state='Maharashtra', pincode='411001', pan_number='AABCT1332M',
    )
    switch('ORGANIZATION', other, 'expenses', False)
    assert features_by_branch(owner, [branch])[str(branch.pk)]['expenses'] is True


def test_only_super_admin_can_change_switches(api_client, make_user, super_admin, org):
    body = {'scope': 'ORGANIZATION', 'target_id': str(org.pk), 'feature': 'today_screen', 'enabled': True}
    for role in (Role.OWNER, Role.MANAGER, Role.TECHNICIAN):
        api_client.force_authenticate(make_user(role=role))
        assert api_client.post(URL, body, format='json').status_code == 403
        assert api_client.get(URL, {'organization': org.pk}).status_code == 403
    assert not FeatureSwitch.objects.exists()

    api_client.force_authenticate(super_admin)
    assert api_client.post(URL, body, format='json').status_code == 200
    data = api_client.get(URL, {'organization': org.pk}).data
    assert data['organization']['switches'] == {'today_screen': True}
    assert [f['key'] for f in data['features']] == [f.key for f in FEATURES]

    from audit.models import AuditLog
    assert AuditLog.objects.filter(action='FEATURE_SWITCH', user=super_admin).count() == 1

    assert api_client.post(URL, {**body, 'enabled': None}, format='json').status_code == 200
    assert not FeatureSwitch.objects.exists()


@pytest.mark.parametrize('change', [
    {'feature': 'nope'}, {'scope': 'USER', 'feature': 'upi_qr'}, {'enabled': 'maybe'},
])
def test_invalid_switches_are_rejected(api_client, super_admin, org, change):
    api_client.force_authenticate(super_admin)
    body = {'scope': 'ORGANIZATION', 'target_id': str(org.pk), 'feature': 'gst', 'enabled': True, **change}
    assert api_client.post(URL, body, format='json').status_code == 400


def test_profile_lists_features_for_the_menu(auth_client, branch, org):
    switch('ORGANIZATION', org, 'gst', False)
    disabled = auth_client.get('/api/core/users/me/').data['disabled_features']
    assert disabled == {str(branch.pk): ['today_screen', 'gst']}


def test_super_admin_keeps_access(api_client, super_admin, branch, org):
    switch('ORGANIZATION', org, 'gst', False)
    assert features_by_branch(super_admin, [branch])[str(branch.pk)]['gst'] is True


def test_messages_off_still_sends_the_delivery_otp(job, branch, org):
    from notifications.models import NotificationLog
    from notifications.services import NotificationService
    from notifications.defaults import ensure_default_notification_templates
    ensure_default_notification_templates(branch)
    switch('ORGANIZATION', org, 'customer_messages', False)

    NotificationService.on_job_created(job)
    assert not NotificationLog.objects.filter(channel__in=['SMS', 'WHATSAPP']).exists()
    NotificationService.send_delivery_otp(job, '123456')
    assert NotificationLog.objects.filter(channel__in=['SMS', 'WHATSAPP']).exists()


def test_upi_qr_can_be_switched_off(make_invoice, branch, org):
    from decimal import Decimal
    from billing.upi import build_upi_link
    branch.upi_id, branch.upi_qr_enabled = 'shop@okbank', True
    branch.save()
    invoice = make_invoice(is_finalized=True, total_amount=Decimal('100'))
    assert build_upi_link(invoice)
    switch('BRANCH', branch, 'upi_qr', False)
    assert build_upi_link(invoice) == ''
    assert branch_has_feature(branch, 'service_reminders') is True


def test_reminders_due_while_off_are_never_sent(job, org):
    from django.utils import timezone
    from marketing.models import ServiceReminder
    from marketing.tasks import process_due_service_reminders
    from notifications.models import NotificationLog
    reminder = ServiceReminder.objects.create(
        branch=job.branch, job=job, customer=job.customer, reminder_type='REMINDER_1',
        scheduled_date=timezone.localdate(),
    )
    switch('ORGANIZATION', org, 'service_reminders', False)
    assert process_due_service_reminders.run() == 0
    reminder.refresh_from_db()
    assert reminder.status == 'CANCELLED'
    switch('ORGANIZATION', org, 'service_reminders', True)
    assert process_due_service_reminders.run() == 0
    assert not NotificationLog.objects.filter(delivery_context__has_key='service_reminder_id').exists()
