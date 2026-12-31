"""
Keep records from pointing at another business's records.

DRF looks up related records by ID alone, so without these checks a user could
link their own job to another business's customer and then read that customer's
details. Serializers in this project extend TenantModelSerializer, which checks
every related record it accepts.
"""

from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from core.models import Branch, Organization, Role, User

# Where to find the branch of records that have no branch of their own.
PARENTS = (
    'job', 'customer', 'invoice', 'inventory_item', 'item', 'purchase',
    'purchase_order', 'enquiry', 'transfer',
)
# Records that may be shared by every business when they have no branch.
SHARED_WITHOUT_BRANCH = {'InventoryCategory', 'InventoryItem', 'OutsourceVendor'}


def can_use(user, record):
    """Return whether the user may link to this record."""
    if user.role == Role.SUPER_ADMIN:
        return True
    if isinstance(record, Organization):
        return record.pk == user.organization_id
    if isinstance(record, User):
        return record.organization_id is not None and record.organization_id == user.organization_id
    if isinstance(record, Branch):
        return user.has_branch_access(record)
    if hasattr(record, 'branch_id'):
        if record.branch_id is None:
            return type(record).__name__ in SHARED_WITHOUT_BRANCH
        return user.has_branch_access(record.branch)
    for name in PARENTS:
        parent = getattr(record, name, None)
        if parent is not None:
            return can_use(user, parent)
    return False


def get_usable(request, model, pk, message):
    """Return the record, or raise the same error as if it did not exist."""
    record = model.objects.filter(pk=pk).first()
    if record is None or not can_use(request.user, record):
        raise serializers.ValidationError(message)
    return record


class TenantPrimaryKeyRelatedField(serializers.PrimaryKeyRelatedField):
    """Treats records the user has no access to as if they did not exist."""

    def to_internal_value(self, data):
        record = super().to_internal_value(data)
        request = self.context.get('request')
        assert request is not None, (
            f"Pass context={{'request': request}} to {type(self.root).__name__} "
            f"so that '{self.field_name}' can be checked."
        )
        if not can_use(request.user, record):
            self.fail('does_not_exist', pk_value=data)
        return record


class TenantModelSerializer(serializers.ModelSerializer):
    serializer_related_field = TenantPrimaryKeyRelatedField


def shared_or_own(queryset, user):
    """Lists such as HSN codes: the common entries plus the business's own."""
    if user.role == Role.SUPER_ADMIN:
        return queryset.filter(organization__isnull=True)
    return queryset.filter(Q(organization__isnull=True) | Q(organization=user.organization_id))


def list_owner(user):
    """Who owns a new list entry. None means every business sees it."""
    return None if user.role == Role.SUPER_ADMIN else user.organization


def check_can_edit_list_entry(user, entry):
    if entry.organization_id is None and user.role != Role.SUPER_ADMIN:
        raise PermissionDenied(
            'This entry is shared by all businesses, so it cannot be changed. Add your own instead.'
        )
