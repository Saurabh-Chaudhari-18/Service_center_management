"""Front-desk staff and technicians can do their work, and only their work."""
import pytest

from core.models import Role
from jobs.models import JobStatus
from tests.conftest import bh

pytestmark = pytest.mark.django_db


@pytest.fixture
def as_role(api_client, make_user, make_job, customer, branch):
    """Return (post, job) for a user of the role, assigned when a technician."""
    def _as(role, status=JobStatus.RECEIVED):
        user = make_user(role=role)
        job = make_job(customer, status=status)
        if role == Role.TECHNICIAN:
            job.assigned_technician = user
            job.save()
        api_client.force_authenticate(user=user)

        def post(action, data=None):
            response = api_client.post(
                f'/api/jobs/{job.id}/{action}/', data or {}, format='json', **bh(branch)
            )
            job.refresh_from_db()
            return response
        return post, job
    return _as


@pytest.mark.parametrize('role', [Role.TECHNICIAN, Role.RECEPTIONIST])
def test_staff_can_add_notes_and_update_status(as_role, role):
    post, job = as_role(role)
    assert post('add-note', {'note': 'Checked in'}).status_code == 201
    assert post('update-status', {'new_status': 'DIAGNOSIS'}).status_code == 200
    assert job.status == JobStatus.DIAGNOSIS


@pytest.mark.parametrize('role', [Role.TECHNICIAN, Role.RECEPTIONIST])
def test_staff_can_deliver_with_otp(as_role, role):
    post, job = as_role(role, JobStatus.READY_FOR_DELIVERY)
    otp, _ = job.generate_delivery_otp()
    assert post('deliver', {'otp': otp}).status_code == 200
    assert job.status == JobStatus.DELIVERED


@pytest.mark.parametrize('role', [Role.TECHNICIAN, Role.RECEPTIONIST])
def test_staff_cannot_skip_delivery_proof(as_role, role):
    post, job = as_role(role, JobStatus.READY_FOR_DELIVERY)
    assert post('update-status', {'new_status': 'DELIVERED'}).status_code == 400
    assert job.status == JobStatus.READY_FOR_DELIVERY


def test_technician_cannot_approve_for_the_customer(as_role):
    post, job = as_role(Role.TECHNICIAN, JobStatus.ESTIMATE_SHARED)
    assert post('update-status', {'new_status': 'APPROVED'}).status_code == 400
    assert job.status == JobStatus.ESTIMATE_SHARED


@pytest.mark.parametrize('role', [Role.TECHNICIAN, Role.RECEPTIONIST])
def test_staff_cannot_assign_technicians(as_role, technician, role):
    post, _ = as_role(role)
    response = post('assign-technician', {'technician_id': str(technician.id)})
    assert response.status_code == 403


def test_offered_transitions_match_what_the_role_may_set(as_role, api_client, branch):
    _, job = as_role(Role.RECEPTIONIST, JobStatus.READY_FOR_DELIVERY)
    data = api_client.get(f'/api/jobs/{job.id}/', **bh(branch)).data
    offered = {t['value'] for t in data['allowed_transitions']}
    assert 'DELIVERED' not in offered
    assert 'REPAIR_IN_PROGRESS' in offered


def test_rejected_job_keeps_reason_and_can_be_returned(as_role):
    post, job = as_role(Role.RECEPTIONIST, JobStatus.ESTIMATE_SHARED)
    post('record-customer-response', {'approved': False, 'rejection_reason': 'Too expensive'})
    assert job.status == JobStatus.REJECTED
    assert job.customer_rejection_reason == 'Too expensive'

    assert post('update-status', {'new_status': 'READY_FOR_DELIVERY'}).status_code == 200
    otp, _ = job.generate_delivery_otp()
    assert post('deliver', {'otp': otp}).status_code == 200


def test_rejected_job_cannot_be_diagnosed_again(as_role):
    post, _ = as_role(Role.TECHNICIAN, JobStatus.REJECTED)
    assert post('add-diagnosis', {'diagnosis_notes': 'Again'}).status_code == 400
