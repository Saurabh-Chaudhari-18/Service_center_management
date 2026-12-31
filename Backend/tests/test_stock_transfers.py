"""Stock transfers work for managers who only belong to one of the branches."""
import pytest

from core.models import Branch, Role
from inventory.models import InventoryItem

URL = '/api/inventory/transfers/'
pytestmark = pytest.mark.django_db


@pytest.fixture
def other_branch(org):
    return Branch.objects.create(
        organization=org, name='Pune Branch', code='PUN', state_code='27',
    )


def _login(client, user):
    client.force_authenticate(user=user)
    return client


def test_receiving_manager_can_complete_transfer(
    api_client, make_user, make_inventory_item, branch, other_branch,
):
    item = make_inventory_item(quantity=10)
    owner = make_user(role=Role.OWNER)
    owner.branches.add(other_branch)
    sender = make_user(role=Role.MANAGER)
    receiver = make_user(role=Role.MANAGER)
    receiver.branches.set([other_branch])

    created = _login(api_client, owner).post(URL, {
        'from_branch': str(branch.id), 'to_branch': str(other_branch.id),
        'items': [{'inventory_item': str(item.id), 'quantity': 4}],
    }, format='json')
    assert created.status_code == 201, created.data
    detail = f"{URL}{created.data['id']}/"

    sent = _login(api_client, sender).post(f'{detail}dispatch/')
    assert sent.status_code == 200, sent.data

    _login(api_client, receiver)
    assert api_client.get(URL).status_code == 200
    received = api_client.post(f'{detail}complete/')
    assert received.status_code == 200, received.data

    item.refresh_from_db()
    assert item.quantity == 6
    assert InventoryItem.objects.get(branch=other_branch, name=item.name).quantity == 4


def test_unrelated_manager_cannot_see_transfer(
    api_client, make_user, org, branch, other_branch,
):
    from inventory.models import StockTransfer

    third = Branch.objects.create(organization=org, name='Third', code='TRD', state_code='27')
    transfer = StockTransfer.objects.create(
        from_branch=branch, to_branch=other_branch, initiated_by=make_user(role=Role.OWNER),
    )
    outsider = make_user(role=Role.MANAGER)
    outsider.branches.set([third])
    response = _login(api_client, outsider).get(f'{URL}{transfer.id}/')
    assert response.status_code == 404
