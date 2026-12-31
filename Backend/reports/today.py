"""Figures for the owner's Today screen."""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DateTimeField, DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

LIST_SIZE = 10
MONEY = DecimalField(max_digits=14, decimal_places=2)


def build_today(user, branches):
    from core.features import features_by_branch
    from core.models import RolePermission

    branches = list(branches)
    features = features_by_branch(user, branches)
    may = RolePermission.get_permissions_for_role(user.role)

    def with_feature(key):
        return [branch for branch in branches if features[str(branch.pk)][key]]

    today = timezone.localdate()
    show_jobs = may.get('canViewJobCards')
    show_money = may.get('canViewBilling')
    return {
        'date': today,
        'jobs': _jobs(branches, today) if show_jobs else None,
        'late': _late(branches, today) if show_jobs else None,
        'waiting': _waiting(branches, today) if show_jobs else None,
        'money': _money(branches, with_feature('expenses'), today) if show_money else None,
        'owed': _owed(branches, today) if show_money else None,
        'low_stock': (
            _low_stock(with_feature('inventory'))
            if may.get('canViewInventory') and with_feature('inventory') else None
        ),
    }


def _jobs(branches, today):
    from jobs.models import JobCard
    return JobCard.objects.filter(branch__in=branches).aggregate(
        received=Count('id', filter=Q(received_date=today)),
        delivered=Count('id', filter=Q(delivery_date__date=today)),
    )


def _job_row(job, days):
    return {
        'id': str(job.pk),
        'job_number': job.job_number,
        'item': f'{job.brand} {job.model}'.strip(),
        'customer_name': job.customer.get_full_name(),
        'customer_mobile': job.customer.mobile,
        'status': job.status,
        'technician': job.assigned_technician.get_full_name() if job.assigned_technician else None,
        'days': days,
    }


def _late(branches, today):
    """Work still to be done after its promised date."""
    from jobs.models import JobCard, JobStatus
    jobs = JobCard.objects.filter(
        branch__in=branches, estimated_completion_date__lt=today,
    ).exclude(status__in=[
        JobStatus.READY_FOR_DELIVERY, JobStatus.DELIVERED, JobStatus.CANCELLED, JobStatus.REJECTED,
    ])
    rows = jobs.select_related('customer', 'assigned_technician').order_by('estimated_completion_date')
    return {
        'count': jobs.count(),
        'items': [_job_row(job, (today - job.estimated_completion_date).days) for job in rows[:LIST_SIZE]],
    }


def _waiting(branches, today):
    """Finished items the customer has not collected."""
    from jobs.models import JobCard, JobStatus, JobStatusHistory
    became_ready = JobStatusHistory.objects.filter(
        job=OuterRef('pk'), to_status=JobStatus.READY_FOR_DELIVERY,
    ).order_by('-created_at').values('created_at')[:1]
    jobs = JobCard.objects.filter(
        branch__in=branches, status=JobStatus.READY_FOR_DELIVERY,
    ).annotate(ready_since=Coalesce(Subquery(became_ready), F('updated_at'), output_field=DateTimeField()))
    rows = jobs.select_related('customer', 'assigned_technician').order_by('ready_since')
    return {
        'count': jobs.count(),
        'over_week': jobs.filter(ready_since__date__lte=today - timedelta(days=7)).count(),
        'items': [
            _job_row(job, (today - timezone.localdate(job.ready_since)).days) for job in rows[:LIST_SIZE]
        ],
    }


def _money(branches, expense_branches, today):
    from billing.models import InvoiceStatus, Payment, PaymentMethod
    from expenses.models import Expense
    # Same rules as the revenue report, so both show the same total.
    methods = Payment.objects.filter(
        invoice__branch__in=branches, invoice__is_finalized=True,
        payment_date__date=today, is_verified=True,
    ).exclude(invoice__status=InvoiceStatus.CANCELLED).values('payment_method').annotate(
        total=Sum('amount'), payments=Count('id'),
    ).order_by('-total')
    labels = dict(PaymentMethod.choices)
    spent = None
    if expense_branches:
        spent = Expense.objects.filter(
            branch__in=expense_branches, expense_date=today,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0')
    return {
        'received': sum((row['total'] for row in methods), Decimal('0')),
        'methods': [
            {'name': labels.get(row['payment_method'], row['payment_method']),
             'total': row['total'], 'payments': row['payments']}
            for row in methods
        ],
        'spent': spent,
    }


def _owed(branches, today):
    from billing.models import CreditNote, Invoice, InvoiceStatus
    credited = CreditNote.objects.filter(invoice=OuterRef('pk')).order_by().values('invoice').annotate(
        total=Sum('total_amount'),
    ).values('total')
    invoices = Invoice.objects.filter(
        branch__in=branches, is_finalized=True,
    ).exclude(status=InvoiceStatus.CANCELLED).annotate(
        due=F('total_amount') - F('paid_amount') - Coalesce(
            Subquery(credited, output_field=MONEY), Value(Decimal('0')), output_field=MONEY,
        ),
    ).filter(due__gt=0)
    totals = invoices.aggregate(count=Count('id'), total=Sum('due'))
    return {
        'count': totals['count'],
        'total': totals['total'] or Decimal('0'),
        'items': [
            {'id': str(invoice.pk), 'invoice_number': invoice.invoice_number,
             'customer_name': invoice.customer_name, 'customer_mobile': invoice.customer_mobile,
             'due': invoice.due, 'days': max((today - invoice.invoice_date).days, 0)}
            for invoice in invoices.order_by('invoice_date')[:LIST_SIZE]
        ],
    }


def _low_stock(branches):
    from inventory.models import InventoryItem
    items = InventoryItem.objects.filter(
        branch__in=branches, is_active=True, quantity__lte=F('low_stock_threshold'),
    )
    return {
        'count': items.count(),
        'items': [
            {'id': str(item.pk), 'name': item.name, 'quantity': item.quantity}
            for item in items.order_by('quantity', 'name')[:LIST_SIZE]
        ],
    }
