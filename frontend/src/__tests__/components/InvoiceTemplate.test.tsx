import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { InvoiceTemplate } from "@/components/billing/InvoiceTemplate";
import type { Invoice } from "@/types";

const invoice = (overrides: object = {}) =>
  ({
    id: "1",
    invoice_number: "INV-1",
    invoice_date: "2026-01-10",
    customer_name: "Asha",
    customer_mobile: "9999999999",
    subtotal: 1000,
    total_tax: 180,
    total_amount: 1180,
    paid_amount: 180,
    balance_due: 1000,
    discount_amount: 0,
    line_items: [],
    branch_details: { name: "Pune", effective_upi_id: "shop@okbank" },
    ...overrides,
  }) as unknown as Invoice;

describe("InvoiceTemplate payment details", () => {
  it("shows the QR with the balance due", () => {
    render(
      <InvoiceTemplate
        invoice={invoice({ upi_payment: { link: "upi://pay", qr: "data:image/svg+xml;base64,AA" } })}
      />,
    );
    expect(screen.getByAltText("UPI payment QR code")).toHaveAttribute(
      "src",
      "data:image/svg+xml;base64,AA",
    );
    expect(screen.getByText(/Scan to pay ₹1000.00/)).toBeInTheDocument();
  });

  it("never prints placeholder bank details", () => {
    const { container } = render(<InvoiceTemplate invoice={invoice({ upi_payment: null })} />);
    expect(container.textContent).not.toMatch(/HDFC|50200012345678|A\/c No/);
    expect(screen.queryByAltText("UPI payment QR code")).toBeNull();
  });

  it("prints the saved bank details", () => {
    render(
      <InvoiceTemplate
        invoice={invoice({
          branch_details: {
            name: "Pune",
            effective_bank_name: "SBI",
            effective_bank_account_number: "123456",
            effective_bank_ifsc: "SBIN0001",
          },
        })}
      />,
    );
    expect(screen.getByText("123456", { exact: false })).toBeInTheDocument();
  });
});
