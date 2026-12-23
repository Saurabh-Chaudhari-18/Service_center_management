"""
Paid features that the platform owner (Super Admin) can switch on or off.

A switch can be set for an organization, a branch or a single user. The most
specific one wins: user, then branch, then organization, then the default.

Job cards, customers, billing, branches and staff are not listed because the
rest of the app depends on them.
"""

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Q
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied


@dataclass(frozen=True)
class Feature:
    key: str
    name: str
    description: str
    default: bool = True
    requires: str = ''
    # API paths that belong to this feature, relative to /api/.
    paths: tuple = ()
    # False when the feature runs in the background or on documents, where
    # there is no user to check.
    per_user: bool = True


FEATURES = (
    Feature('today_screen', 'Today screen',
            'Late jobs, items to collect, money received and money owed on one page',
            default=False, paths=('reports/today',)),
    Feature('work_schedule', 'Work schedule', 'Promised dates and technician workload',
            paths=('jobs/schedule',)),
    Feature('pickups', 'Pickup & drop', 'Collecting and returning items at the customer\'s address',
            paths=('jobs/pickups',)),
    Feature('outsourcing', 'Outsourcing', 'Sending repairs to outside vendors',
            paths=('jobs/outsource-vendors', 'jobs/outsourced-repairs', 'jobs/[^/]+/outsource')),
    Feature('enquiries', 'Enquiries', 'Leads that are not customers yet', paths=('enquiries',)),
    Feature('inventory', 'Inventory', 'Stock, categories and transfers between branches',
            paths=('inventory/(?!purchases(?:[/.]|$))[^/]+',)),
    Feature('purchases', 'Suppliers & purchases', 'Suppliers, purchase bills, orders and vendor payments',
            requires='inventory', paths=('suppliers', 'inventory/purchases')),
    Feature('expenses', 'Expenses', 'Daily expenses and receipts', paths=('expenses',)),
    Feature('ledger', 'Customer ledger', 'Customer balances and receipts', paths=('customers/ledger',)),
    Feature('gst', 'GST dashboard', 'GST returns, input credit and HSN codes',
            paths=('gst', 'reports/gst-summary', 'reports/gstr1-export')),
    # Revenue, profit and pending-job totals stay on: the dashboard uses them.
    Feature('reports', 'Business reports', 'Technician, stock and customer reports with Excel export',
            paths=('reports/(?:technician-productivity|inventory-consumption|low-stock|'
                   'customer-analysis|export-excel)',)),
    Feature('customer_messages', 'WhatsApp & SMS messages',
            'Automatic job and payment messages. Delivery OTPs and emails are always sent',
            per_user=False, paths=('notifications/send', 'notifications/logs/[^/]+/retry')),
    Feature('service_reminders', 'Service reminders', 'Reminders and review requests after delivery',
            requires='customer_messages', per_user=False, paths=('marketing',)),
    Feature('upi_qr', 'UPI QR on invoices', 'Lets branches print a QR code for the balance due',
            per_user=False),
)
FEATURES_BY_KEY = {feature.key: feature for feature in FEATURES}

# "(?=[/.]|$)" also covers format suffixes such as /api/jobs/pickups.json.
_PATHS = [
    (re.compile(rf'^/api/{path}(?=[/.]|$)'), feature.key)
    for feature in FEATURES for path in feature.paths
]


class FeatureDisabled(PermissionDenied):
    default_detail = 'This feature is not included in your plan. Please contact your provider.'
    default_code = 'feature_disabled'


def feature_for_path(path):
    return next((key for pattern, key in _PATHS if pattern.match(path)), None)


class _Switches:
    """The saved switches that apply to some branches and, optionally, a user."""

    def __init__(self, *, organization_ids, branches=(), user=None):
        from core.models import FeatureSwitch
        Scope = FeatureSwitch.Scope
        organization_ids = {pk for pk in organization_ids if pk}
        wanted = Q(scope=Scope.ORGANIZATION, target_id__in=organization_ids)
        wanted |= Q(scope=Scope.BRANCH, target_id__in=[branch.pk for branch in branches])
        if user is not None:
            wanted |= Q(scope=Scope.USER, target_id=user.pk)
        self.user = user
        self.values = defaultdict(dict)
        for switch in FeatureSwitch.objects.filter(wanted):
            self.values[(switch.scope, switch.target_id)][switch.feature] = switch.enabled

    def is_on(self, key, *, organization_id, branch=None):
        from core.models import FeatureSwitch
        Scope = FeatureSwitch.Scope
        feature = FEATURES_BY_KEY[key]
        if feature.requires and not self.is_on(
            feature.requires, organization_id=organization_id, branch=branch,
        ):
            return False
        scopes = [
            (Scope.USER, self.user.pk) if self.user is not None and feature.per_user else None,
            (Scope.BRANCH, branch.pk) if branch is not None else None,
            (Scope.ORGANIZATION, organization_id),
        ]
        for scope in filter(None, scopes):
            if key in self.values.get(scope, {}):
                return self.values[scope][key]
        return feature.default


def _is_super_admin(user):
    from core.models import Role
    return user is not None and user.role == Role.SUPER_ADMIN


def features_by_branch(user, branches):
    """Return {branch id: {feature key: bool}} for a user."""
    branches = list(branches)
    if _is_super_admin(user):
        return {str(branch.pk): dict.fromkeys(FEATURES_BY_KEY, True) for branch in branches}
    switches = _Switches(
        organization_ids=[branch.organization_id for branch in branches],
        branches=branches, user=user,
    )
    return {
        str(branch.pk): {
            key: switches.is_on(key, organization_id=branch.organization_id, branch=branch)
            for key in FEATURES_BY_KEY
        }
        for branch in branches
    }


def branch_has_feature(branch, key):
    """Check a feature where no user is involved, such as background messages."""
    if branch is None:
        return FEATURES_BY_KEY[key].default
    switches = _Switches(organization_ids=[branch.organization_id], branches=[branch])
    return switches.is_on(key, organization_id=branch.organization_id, branch=branch)


def _mentioned_branch_ids(request):
    """Every branch the request names, so one allowed branch cannot hide another."""
    values = [
        request.parser_context.get('kwargs', {}).get('branch_id') if request.parser_context else None,
        request.query_params.get('branch'),
        request.headers.get('X-Branch-ID'),
    ]
    if request.method not in permissions.SAFE_METHODS and hasattr(request.data, 'get'):
        values += [request.data.get('branch'), request.data.get('branch_id')]
    ids = set()
    for value in values:
        try:
            ids.add(uuid.UUID(str(value)))
        except ValueError:
            continue
    return ids


def enforce_feature_access(request, user):
    """Reject API calls to a feature that is switched off for this user."""
    key = feature_for_path(request.path_info)
    if key is None or _is_super_admin(user):
        return
    accessible = list(user.get_accessible_branches())
    mentioned = _mentioned_branch_ids(request)
    # Without a branch the views cover every accessible one, so all must be on.
    branches = [branch for branch in accessible if branch.pk in mentioned] or accessible
    switches = _Switches(
        organization_ids=[user.organization_id], branches=branches, user=user,
    )
    for branch in branches or [None]:
        if not switches.is_on(key, organization_id=user.organization_id, branch=branch):
            raise FeatureDisabled()
