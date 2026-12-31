import React from "react";
import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { mockAuthValue, renderWithQuery } from "../test-utils";

const { getToday } = vi.hoisted(() => ({ getToday: vi.fn() }));

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => mockAuthValue("OWNER"),
  ProtectedRoute: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/layout/Layout", () => ({
  AppLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Header: ({ title }: { title: string }) => <h1>{title}</h1>,
}));
vi.mock("@/lib/api", () => ({ reportsApi: { getToday } }));

import TodayPage from "@/app/today/page";
import { whatsappLink } from "@/app/today/ClientPage";

const data = {
  date: "2026-12-24",
  jobs: { received: 4, delivered: 2 },
  late: { count: 0, items: [] },
  waiting: null,
  money: { received: "300.00", spent: null, methods: [{ name: "Cash", total: "300.00", payments: 2 }] },
  owed: {
    count: 12,
    total: "8000.00",
    items: [{ id: "i1", invoice_number: "INV-1", customer_name: "Ravi", customer_mobile: "9876543210", due: "700.00", days: 5 }],
  },
  low_stock: null,
};

describe("Today page", () => {
  beforeEach(() => {
    getToday.mockResolvedValue(data);
  });

  it("shows money owed with a ready WhatsApp message", async () => {
    renderWithQuery(<TodayPage />);
    const link = await screen.findByRole("link", { name: "WhatsApp Ravi" });
    expect(link).toHaveAttribute("href", expect.stringContaining("https://wa.me/919876543210?text="));
    expect(decodeURIComponent(link.getAttribute("href")!)).toContain("₹700.00 is due on invoice INV-1");
    expect(screen.getByText("Oldest 1 of 12")).toBeInTheDocument();
    expect(screen.getByText("Nothing is late.")).toBeInTheDocument();
  });

  it("leaves out sections the plan does not include", async () => {
    renderWithQuery(<TodayPage />);
    await screen.findByText("Late jobs");
    expect(screen.queryByText("Low stock")).not.toBeInTheDocument();
    expect(screen.queryByText("Ready, not collected")).not.toBeInTheDocument();
    expect(screen.queryByText(/Spent/)).not.toBeInTheDocument();
  });

  it("offers a retry when loading fails", async () => {
    getToday.mockRejectedValue(new Error("down"));
    renderWithQuery(<TodayPage />);
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("whatsappLink", () => {
  it("adds the country code and refuses unusable numbers", () => {
    expect(whatsappLink("098765 43210", "Hi")).toBe("https://wa.me/919876543210?text=Hi");
    expect(whatsappLink("+91 98765 43210", "Hi")).toBe("https://wa.me/919876543210?text=Hi");
    expect(whatsappLink("123", "Hi")).toBeNull();
  });
});
