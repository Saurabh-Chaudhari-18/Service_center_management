"""Atomic application workflows for invoices and customer balances."""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from audit.services import AuditLogService
from core.exceptions import BusinessRuleViolation
from marketing.models import CustomerLedgerEntry
from marketing.services import append_customer_ledger_entry
from notifications.services import NotificationService


class BillingWorkflowService:
    @staticmethod
    def lock_editable(invoice_pk):
        """Lock an invoice for editing. Must run inside a transaction."""
        from billing.models import Invoice, InvoiceStatus

        invoice = Invoice.objects.select_for_update().get(pk=invoice_pk)
        if invoice.is_finalized:
            raise BusinessRuleViolation(
                'Cannot modify a finalized invoice. Issue a credit note instead.'
            )
        if invoice.status == InvoiceStatus.CANCELLED:
            raise BusinessRuleViolation('Cannot modify a cancelled invoice.')
        return invoice

    @staticmethod
    def recalculate(invoice):
        """Refresh totals after an edit without dropping below money received."""
        invoice.calculate_totals()
        if invoice.total_amount < invoice.paid_amount:
            raise BusinessRuleViolation(
                f'Invoice total cannot be less than the amount already paid ({invoice.paid_amount}).'
            )
        invoice.save()

    @staticmethod
    def change_line_stock(line_item, delta, reason, user):
        """Return (+) or take (-) stock for a part sold directly on an invoice."""
        # Parts consumed by a job were already deducted when they were used.
        if not delta or not line_item.inventory_item or line_item.job_part_usage_id:
            return
        if delta > 0:
            line_item.inventory_item.add_stock(quantity=delta, reason=reason, user=user)
        else:
            line_item.inventory_item.deduct_stock(quantity=-delta, reason=reason, user=user)

    @classmethod
    def add_line_item(cls, invoice_pk, item_data, user):
        from billing.models import InvoiceEditHistory, InvoiceEditType, InvoiceLineItem

        with transaction.atomic():
            invoice = cls.lock_editable(invoice_pk)
            line_item = InvoiceLineItem.objects.create(invoice=invoice, **item_data)
            cls.change_line_stock(
                line_item, -line_item.quantity,
                f'Added to Invoice {invoice.invoice_number}', user,
            )
            cls.recalculate(invoice)
            InvoiceEditHistory.objects.create(
                invoice=invoice,
                edited_by=user,
                edit_type=InvoiceEditType.LINE_ITEM_ADDED,
                summary=f'Added: {line_item.description} (\u20b9{line_item.amount})'[:500],
                new_values={
                    'description': line_item.description,
                    'amount': str(line_item.amount),
                    'quantity': line_item.quantity,
                },
            )
        return line_item

    @classmethod
    def remove_line_item(cls, invoice_pk, item_id, user):
        from billing.models import InvoiceEditHistory, InvoiceEditType

        with transaction.atomic():
            invoice = cls.lock_editable(invoice_pk)
            line_item = invoice.line_items.get(pk=item_id)
            cls.change_line_stock(
                line_item, line_item.quantity,
                f'Line item removed from Invoice {invoice.invoice_number}', user,
            )
            description, amount = line_item.description, str(line_item.amount)
            line_item.delete()
            cls.recalculate(invoice)
            InvoiceEditHistory.objects.create(
                invoice=invoice,
                edited_by=user,
                edit_type=InvoiceEditType.LINE_ITEM_REMOVED,
                summary=f'Removed: {description} (\u20b9{amount})'[:500],
                old_values={'description': description, 'amount': amount},
            )

    @classmethod
    def cancel(cls, invoice_pk, reason, user):
        """Cancel once: return direct-sale stock and reverse the customer's debt."""
        from billing.models import (
            Invoice, InvoiceEditHistory, InvoiceEditType, InvoiceStatus,
        )

        with transaction.atomic():
            invoice = Invoice.objects.select_for_update().get(pk=invoice_pk)
            if invoice.status == InvoiceStatus.CANCELLED:
                raise BusinessRuleViolation('Invoice is already cancelled.')
            if invoice.paid_amount > Decimal('0'):
                raise BusinessRuleViolation(
                    'Cannot cancel invoice with payments. Create a credit note instead.'
                )
            if invoice.credit_notes.exists():
                raise BusinessRuleViolation(
                    'Cannot cancel invoice with credit notes. Credit the remaining balance instead.'
                )
            for item in invoice.line_items.select_related('inventory_item'):
                cls.change_line_stock(
                    item, item.quantity,
                    f'Invoice {invoice.invoice_number} cancelled', user,
                )

            charge = CustomerLedgerEntry.objects.filter(
                reference_type='INVOICE',
                reference_id=str(invoice.pk),
                entry_type='CREDIT',
            ).select_related('branch', 'customer').first()
            if charge:
                append_customer_ledger_entry(
                    branch=charge.branch,
                    customer=charge.customer,
                    entry_type='DEBIT',
                    amount=charge.amount,
                    description=f'Invoice cancelled - {invoice.invoice_number}',
                    reference_type='ADJUSTMENT',
                    reference_id=f'cancel:{invoice.pk}',
                    created_by=user,
                    notes=f'Auto-generated reversal of Invoice {invoice.invoice_number}',
                )

            old_status = invoice.status
            invoice.status = InvoiceStatus.CANCELLED
            invoice.notes = f'{invoice.notes}\n\nCANCELLED: {reason}'.strip()
            invoice.save(update_fields=['status', 'notes', 'updated_at'])
            InvoiceEditHistory.objects.create(
                invoice=invoice,
                edited_by=user,
                edit_type=InvoiceEditType.CANCELLED,
                summary=f'Invoice cancelled: {reason}'[:500],
                old_values={'status': old_status},
                new_values={'status': invoice.status},
            )
            AuditLogService.log(
                user=user,
                action='INVOICE_CANCELLED',
                model_name='Invoice',
                object_id=str(invoice.pk),
                details={'invoice_number': invoice.invoice_number, 'reason': reason},
                strict=True,
            )
        return invoice

    @staticmethod
    def _amount_to_charge(invoice):
        """Invoice total, less early payments that never reached the ledger."""
        payments = {str(pk): amount for pk, amount in invoice.payments.values_list('pk', 'amount')}
        posted = set(CustomerLedgerEntry.objects.filter(
            customer_id=invoice.customer_id,
            reference_type='PAYMENT',
            reference_id__in=payments,
        ).values_list('reference_id', flat=True))
        unposted = sum(
            (amount for pk, amount in payments.items() if pk not in posted), Decimal('0')
        )
        return invoice.total_amount - unposted

    @staticmethod
    def finalize(invoice_instance, user):
        from billing.models import Invoice, InvoiceStatus

        with transaction.atomic():
            invoice = Invoice.objects.select_for_update().get(pk=invoice_instance.pk)
            if invoice.is_finalized:
                invoice_instance.refresh_from_db()
                return False
            if invoice.status == InvoiceStatus.CANCELLED:
                raise BusinessRuleViolation('Cannot finalize a cancelled invoice.')
            if not invoice.line_items.exists():
                raise BusinessRuleViolation('Cannot finalize invoice without line items.')
            # Also sets PENDING, PARTIAL or PAID from payments taken before this.
            invoice.calculate_totals()
            invoice.is_finalized = True
            invoice.finalized_at = timezone.now()
            invoice.finalized_by = user
            invoice.save()
            AuditLogService.log(
                user=user,
                action='INVOICE_FINALIZED',
                model_name='Invoice',
                object_id=str(invoice.pk),
                details={
                    'invoice_number': invoice.invoice_number,
                    'total_amount': str(invoice.total_amount),
                },
                strict=True,
            )
            charge = BillingWorkflowService._amount_to_charge(invoice) if invoice.customer_id else 0
            if charge > 0:
                append_customer_ledger_entry(
                    branch=invoice.branch,
                    customer=invoice.customer,
                    entry_type='CREDIT',
                    amount=charge,
                    description=f'Invoice generated - {invoice.invoice_number}',
                    reference_type='INVOICE',
                    reference_id=invoice.pk,
                    entry_date=invoice.invoice_date,
                    created_by=user,
                    notes=f'Auto-generated from Invoice {invoice.invoice_number}',
                )
            NotificationService.on_invoice_created(invoice)
        invoice_instance.refresh_from_db()
        return True

    @staticmethod
    def record_payment(
        invoice_instance,
        amount,
        payment_method,
        user,
        reference='',
        notes='',
        idempotency_key=None,
    ):
        from billing.models import Invoice, InvoiceStatus, Payment

        if amount <= 0:
            raise BusinessRuleViolation('Payment amount must be positive.')
        with transaction.atomic():
            invoice = Invoice.objects.select_for_update().get(pk=invoice_instance.pk)
            if idempotency_key:
                existing = Payment.objects.filter(
                    invoice=invoice, idempotency_key=idempotency_key
                ).first()
                if existing:
                    if (
                        existing.amount != amount
                        or existing.payment_method != payment_method
                        or existing.reference != reference
                        or existing.notes != notes
                    ):
                        raise BusinessRuleViolation(
                            'This idempotency key was already used with different payment data.'
                        )
                    invoice_instance.refresh_from_db()
                    return existing
            if invoice.status == InvoiceStatus.CANCELLED:
                raise BusinessRuleViolation('Cannot record payment on cancelled invoice.')
            if amount > invoice.balance_due:
                raise BusinessRuleViolation(
                    f'Payment amount exceeds balance due ({invoice.balance_due}).'
                )
            payment = Payment.objects.create(
                invoice=invoice,
                amount=amount,
                payment_method=payment_method,
                reference=reference,
                notes=notes,
                received_by=user,
                idempotency_key=idempotency_key,
            )
            invoice.paid_amount += amount
            invoice._update_payment_status()
            invoice.save(update_fields=['paid_amount', 'status', 'updated_at'])
            AuditLogService.log(
                user=user,
                action='PAYMENT_RECEIVED',
                model_name='Payment',
                object_id=str(payment.pk),
                details={
                    'invoice_number': invoice.invoice_number,
                    'amount': str(amount),
                    'method': payment_method,
                    'new_balance': str(invoice.balance_due),
                },
                strict=True,
            )
            if invoice.customer_id:
                append_customer_ledger_entry(
                    branch=invoice.branch,
                    customer=invoice.customer,
                    entry_type='DEBIT',
                    amount=amount,
                    description=f'Payment received - {payment_method}',
                    reference_type='PAYMENT',
                    reference_id=str(payment.pk),
                    created_by=user,
                    notes=f'Auto-generated payment against Invoice {invoice.invoice_number}',
                )
            invoice_instance.refresh_from_db()
            return payment
