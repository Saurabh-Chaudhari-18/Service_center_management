"""
Billing services for PDF generation and GST calculations.
"""

from io import BytesIO
from decimal import Decimal
from django.template.loader import render_to_string
from django.conf import settings
from core.utils import format_indian_currency


class InvoiceService:
    """Service class for invoice-related operations."""

    @staticmethod
    def generate_invoice_pdf(invoice):
        """
        Generate PDF for an invoice.
        
        This is a placeholder implementation.
        In production, use a library like ReportLab, WeasyPrint, or an external service.
        """
        try:
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import inch, mm
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
            from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
        except ImportError:
            # Fallback if reportlab not installed
            return InvoiceService._generate_text_invoice(invoice)

        def money(amount):
            # The built-in PDF fonts have no rupee sign and print a black box.
            return format_indian_currency(amount).replace('₹', 'Rs. ')

        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            rightMargin=20*mm,
            leftMargin=20*mm,
            topMargin=20*mm,
            bottomMargin=20*mm
        )
        
        elements = []
        styles = getSampleStyleSheet()
        
        # Custom styles
        title_style = ParagraphStyle(
            'TitleStyle',
            parent=styles['Heading1'],
            fontSize=16,
            alignment=TA_CENTER,
            spaceAfter=10
        )
        
        # Header with branch details
        branch = invoice.branch
        if branch:
            header_data = [
                [Paragraph(f"<b>{branch.name}</b>", styles['Heading2'])],
                [f"{branch.address_line1}"],
                [f"{branch.city}, {branch.state} - {branch.pincode}"],
                [f"GSTIN: {branch.gstin}"],
                [f"Phone: {branch.phone}"],
            ]
        else:
            # Universal invoice — use info from fallback branch
            from core.models import Branch as BranchModel
            fallback_branch = BranchModel.objects.first()
            branch_name = fallback_branch.name if fallback_branch else "Service Center"
            header_data = [
                [Paragraph(f"<b>{branch_name}</b>", styles['Heading2'])],
                [f"{fallback_branch.address_line1}" if fallback_branch else ""],
                [f"{fallback_branch.city}, {fallback_branch.state} - {fallback_branch.pincode}" if fallback_branch else ""],
                [f"GSTIN: {fallback_branch.gstin}" if fallback_branch and fallback_branch.gstin else ""],
                [f"Phone: {fallback_branch.phone}" if fallback_branch else ""],
            ]
        
        header_table = Table(header_data, colWidths=[doc.width])
        header_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTSIZE', (0, 0), (-1, -1), 10),
        ]))
        elements.append(header_table)
        elements.append(Spacer(1, 10*mm))
        
        # Invoice title
        elements.append(Paragraph("TAX INVOICE", title_style))
        elements.append(Spacer(1, 5*mm))
        
        # Invoice details
        job_number = invoice.job.job_number if invoice.job else 'N/A'
        invoice_details = [
            ["Invoice Number:", invoice.invoice_number, "Invoice Date:", str(invoice.invoice_date)],
            ["Job Number:", job_number, "Due Date:", str(invoice.due_date or 'N/A')],
        ]
        if invoice.is_interstate:
            from core.utils import format_place_of_supply
            invoice_details.append([
                "Place of Supply:",
                format_place_of_supply(invoice.customer_state_code),
                "",
                "",
            ])
        
        details_table = Table(invoice_details, colWidths=[doc.width/4]*4)
        details_table.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('BACKGROUND', (0, 0), (0, -1), colors.lightgrey),
            ('BACKGROUND', (2, 0), (2, -1), colors.lightgrey),
        ]))
        elements.append(details_table)
        elements.append(Spacer(1, 5*mm))
        
        # Customer details
        customer_data = [
            ["Bill To:"],
            [invoice.customer_name],
            [invoice.customer_address],
            [f"Mobile: {invoice.customer_mobile}"],
        ]
        if invoice.customer_gstin:
            customer_data.append([f"GSTIN: {invoice.customer_gstin}"])
        
        customer_table = Table(customer_data, colWidths=[doc.width/2])
        customer_table.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('BACKGROUND', (0, 0), (0, 0), colors.lightgrey),
        ]))
        elements.append(customer_table)
        elements.append(Spacer(1, 5*mm))
        
        # Line items
        item_header = ['#', 'Description', 'HSN/SAC', 'Qty', 'Unit', 'Rate', 'Amount']
        item_data = [item_header]
        
        for idx, item in enumerate(invoice.line_items.all(), 1):
            item_data.append([
                str(idx),
                item.description[:50],
                item.hsn_sac_code or '-',
                str(item.quantity),
                item.unit,
                money(item.unit_price),
                money(item.amount),
            ])
        
        items_table = Table(item_data, colWidths=[
            15*mm, doc.width*0.35, 20*mm, 15*mm, 15*mm, 25*mm, 25*mm
        ])
        items_table.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('ALIGN', (1, 1), (1, -1), 'LEFT'),
            ('ALIGN', (5, 1), (6, -1), 'RIGHT'),
        ]))
        elements.append(items_table)
        elements.append(Spacer(1, 5*mm))
        
        # Totals
        totals_data = [
            ['Subtotal:', money(invoice.subtotal)],
        ]
        
        if invoice.is_interstate:
            totals_data.append([f'IGST ({invoice.line_items.first().gst_rate}%):', money(invoice.igst_total)])
        else:
            cgst_rate = invoice.line_items.first().cgst_rate if invoice.line_items.exists() else Decimal('9')
            totals_data.append([f'CGST ({cgst_rate}%):', money(invoice.cgst_total)])
            totals_data.append([f'SGST ({cgst_rate}%):', money(invoice.sgst_total)])
        
        if invoice.discount_amount > 0:
            totals_data.append(['Discount:', f'-{money(invoice.discount_amount)}'])
        
        totals_data.append(['Total:', money(invoice.total_amount)])
        totals_data.append(['Paid:', money(invoice.paid_amount)])
        totals_data.append(['Balance Due:', money(invoice.balance_due)])
        
        totals_table = Table(totals_data, colWidths=[doc.width*0.7, doc.width*0.3])
        totals_table.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('ALIGN', (0, 0), (0, -1), 'RIGHT'),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('LINEABOVE', (0, -1), (-1, -1), 1, colors.black),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ]))
        elements.append(totals_table)
        elements.append(Spacer(1, 10*mm))

        from billing.upi import build_upi_link
        upi_link = build_upi_link(invoice)
        if upi_link:
            from xml.sax.saxutils import escape
            from reportlab.graphics.barcode.qr import QrCodeWidget
            from reportlab.graphics.shapes import Drawing
            qr = Drawing(35*mm, 35*mm)
            qr.add(QrCodeWidget(upi_link, barLevel='M', barWidth=35*mm, barHeight=35*mm))
            upi_table = Table([[qr, Paragraph(
                f"<b>Scan to pay {money(invoice.balance_due)}</b><br/>"
                f"Use any UPI app<br/>UPI ID: {escape(branch.effective_upi_id)}",
                styles['Normal'],
            )]], colWidths=[40*mm, doc.width - 40*mm])
            upi_table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
            elements.append(upi_table)
            elements.append(Spacer(1, 5*mm))
        
        # Terms & Conditions
        if invoice.terms_and_conditions:
            elements.append(Paragraph("<b>Terms & Conditions:</b>", styles['Normal']))
            elements.append(Paragraph(invoice.terms_and_conditions, styles['Normal']))
        
        # Footer
        elements.append(Spacer(1, 20*mm))
        footer_data = [
            ['Authorized Signatory', '', 'Customer Signature'],
        ]
        footer_table = Table(footer_data, colWidths=[doc.width/3]*3)
        footer_table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
        ]))
        elements.append(footer_table)
        
        # Build PDF
        doc.build(elements)
        buffer.seek(0)
        return buffer.getvalue()

    @staticmethod
    def _generate_text_invoice(invoice):
        """Fallback text-based invoice if PDF library not available."""
        lines = [
            "=" * 60,
            f"            TAX INVOICE",
            "=" * 60,
            f"",
            f"Invoice Number: {invoice.invoice_number}",
            f"Invoice Date: {invoice.invoice_date}",
            f"Job Number: {invoice.job.job_number if invoice.job else 'N/A'}",
            f"",
            f"Bill To:",
            f"  {invoice.customer_name}",
            f"  {invoice.customer_address}",
            f"  Mobile: {invoice.customer_mobile}",
            f"",
            "-" * 60,
            f"Items:",
            "-" * 60,
        ]
        
        for item in invoice.line_items.all():
            lines.append(f"  {item.description}")
            lines.append(f"    {item.quantity} x {item.unit_price} = {item.amount}")
        
        lines.extend([
            "-" * 60,
            f"Subtotal: {format_indian_currency(invoice.subtotal)}",
            f"Tax: {format_indian_currency(invoice.total_tax)}",
            f"Total: {format_indian_currency(invoice.total_amount)}",
            f"Paid: {format_indian_currency(invoice.paid_amount)}",
            f"Balance: {format_indian_currency(invoice.balance_due)}",
            "=" * 60,
        ])
        
        return "\n".join(lines).encode('utf-8')

    @staticmethod
    def create_invoice_from_job(job, user, additional_charges=None):
        """
        Create an invoice from a job card.
        Automatically includes all parts used.
        """
        from billing.models import Invoice, InvoiceLineItem
        from core.utils import is_interstate_supply
        
        customer = job.customer
        branch = job.branch
        
        is_interstate = is_interstate_supply(
            branch.state_code,
            customer.state_code
        )
        
        # Create invoice
        invoice = Invoice.objects.create(
            branch=branch,
            job=job,
            customer_name=customer.get_full_name(),
            customer_mobile=customer.mobile,
            customer_email=customer.email,
            customer_address=f"{customer.address_line1}, {customer.city}, {customer.state} - {customer.pincode}",
            customer_gstin=customer.gstin,
            customer_state_code=customer.state_code,
            is_interstate=is_interstate,
            created_by=user
        )
        
        # Add parts
        for part_usage in job.part_usages.all():
            InvoiceLineItem.objects.create(
                invoice=invoice,
                item_type='PART',
                description=part_usage.inventory_item.name,
                hsn_sac_code=part_usage.inventory_item.hsn_code,
                quantity=part_usage.quantity,
                unit=part_usage.inventory_item.unit,
                unit_price=part_usage.unit_price,
                gst_rate=part_usage.inventory_item.gst_rate,
                inventory_item=part_usage.inventory_item,
                job_part_usage=part_usage,
            )
        
        # Add service charge if estimated cost was set
        if job.estimated_cost:
            InvoiceLineItem.objects.create(
                invoice=invoice,
                item_type='SERVICE',
                description='Service/Repair Charge',
                hsn_sac_code='998719',  # SAC for repair services
                quantity=1,
                unit='NOS',
                unit_price=job.estimated_cost,
                gst_rate=branch.default_gst_rate,
            )
        
        # Add any additional charges
        if additional_charges:
            for charge in additional_charges:
                InvoiceLineItem.objects.create(
                    invoice=invoice,
                    item_type=charge.get('type', 'OTHER'),
                    description=charge.get('description', 'Additional Charge'),
                    hsn_sac_code=charge.get('hsn_sac_code', ''),
                    quantity=charge.get('quantity', 1),
                    unit=charge.get('unit', 'NOS'),
                    unit_price=Decimal(str(charge.get('amount', 0))),
                    gst_rate=Decimal(str(charge.get('gst_rate', 18))),
                )
        
        invoice.calculate_totals()
        invoice.save()
        
        return invoice


class CreditNoteService:
    """Generate the customer-facing credit-note document."""

    @staticmethod
    def generate_pdf(note):
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.pdfgen import canvas
        except ImportError:
            return CreditNoteService._generate_text(note)

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        lines = [
            note.branch.name,
            'CREDIT NOTE',
            note.credit_note_number,
            f'Against invoice: {note.invoice.invoice_number}',
            f'Customer: {note.invoice.customer_name}',
            f'Reason: {note.reason}',
            f'Credit before tax: {note.amount}',
            f'CGST: {note.cgst_amount}',
            f'SGST: {note.sgst_amount}',
            f'IGST: {note.igst_amount}',
            f'Total credit: {note.total_amount}',
        ]
        y = 800
        for line in lines:
            pdf.drawString(60, y, str(line))
            y -= 28
        pdf.save()
        buffer.seek(0)
        return buffer.getvalue()

    @staticmethod
    def _generate_text(note):
        return ('\n'.join([
            note.branch.name,
            'CREDIT NOTE',
            note.credit_note_number,
            f'Against invoice: {note.invoice.invoice_number}',
            f'Customer: {note.invoice.customer_name}',
            f'Reason: {note.reason}',
            f'Total credit: {note.total_amount}',
        ])).encode('utf-8')
