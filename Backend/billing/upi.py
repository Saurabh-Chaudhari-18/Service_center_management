"""UPI payment links and QR codes for invoices."""

import base64
from urllib.parse import quote, urlencode

from billing.models import InvoiceStatus
from core.features import branch_has_feature
from core.utils import is_valid_upi_id


def build_upi_link(invoice):
    """
    Return a UPI link for the balance due, or '' if it should not be paid by UPI.

    Drafts are excluded because their total can still change.
    """
    if not invoice.is_finalized or invoice.status == InvoiceStatus.CANCELLED:
        return ''
    if not invoice.branch or not invoice.branch.upi_qr_enabled:
        return ''
    if not branch_has_feature(invoice.branch, 'upi_qr'):
        return ''
    upi_id = invoice.branch.effective_upi_id.strip()
    if not is_valid_upi_id(upi_id):
        return ''
    amount = invoice.balance_due
    if amount <= 0:
        return ''
    return 'upi://pay?' + urlencode({
        'pa': upi_id,
        'pn': invoice.branch.name,
        'am': f'{amount:.2f}',
        'cu': 'INR',
        'tn': f'Invoice {invoice.invoice_number}',
    }, quote_via=quote, safe='@')


def qr_svg_data_uri(text):
    """Render text as a QR code that can be used directly as an image source."""
    from reportlab.graphics.barcode.qr import QrCodeWidget

    code = QrCodeWidget(text, barLevel='M').qr
    code.make()
    count = code.getModuleCount()
    border = 4  # Scanners need this blank margin around the code.
    path = ''.join(
        f'M{col + border} {row + border}h1v1h-1z'
        for row in range(count) for col in range(count) if code.isDark(row, col)
    )
    size = count + 2 * border
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'shape-rendering="crispEdges"><path fill="#fff" d="M0 0h{size}v{size}H0z"/>'
        f'<path d="{path}"/></svg>'
    )
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode()).decode()
