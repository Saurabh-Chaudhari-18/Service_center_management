import React from "react";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { mockAuthValue, renderWithQuery } from "../test-utils";

const { get, set } = vi.hoisted(() => ({ get: vi.fn(), set: vi.fn(() => Promise.resolve()) }));

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => mockAuthValue("SUPER_ADMIN"),
  ProtectedRoute: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/context/ToastContext", () => ({ useToast: () => ({ toast: { success: vi.fn(), error: vi.fn() } }) }));
vi.mock("@/components/layout/Layout", () => ({
  AppLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Header: ({ title }: { title: string }) => <h1>{title}</h1>,
}));
vi.mock("@/lib/api", () => ({
  organizationsApi: { list: () => Promise.resolve({ results: [{ id: "org-1", name: "City Repairs" }] }) },
  featuresApi: { get, set },
}));

import FeaturesPage from "@/app/features/page";
import { featureForRoute } from "@/lib/features";

const feature = (key: string, name: string, extra = {}) => ({
  key, name, description: "", default: true, requires: null, per_user: true, ...extra,
});

describe("Feature Control page", () => {
  beforeEach(() => {
    set.mockClear();
    get.mockResolvedValue({
      features: [
        feature("today_screen", "Today screen", { default: false }),
        feature("gst", "GST dashboard"),
        feature("upi_qr", "UPI QR", { per_user: false }),
      ],
      organization: { id: "org-1", name: "City Repairs", switches: { gst: false } },
      branches: [{ id: "b1", name: "Pune", switches: { gst: true } }],
      users: [{ id: "u1", name: "Asha", email: "a@test.com", role: "Owner", switches: {} }],
    });
  });

  it("shows saved and default states, and names exceptions", async () => {
    renderWithQuery(<FeaturesPage />);
    expect(await screen.findByRole("switch", { name: "Today screen" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "GST dashboard" })).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "UPI QR" })).toBeChecked();
    expect(screen.getByText(/Pune \(on\)/)).toBeInTheDocument();
  });

  it("switches a feature on for the whole business", async () => {
    renderWithQuery(<FeaturesPage />);
    fireEvent.click(await screen.findByRole("switch", { name: "Today screen" }));
    await waitFor(() => expect(set.mock.calls[0]).toEqual(expect.arrayContaining([
      { scope: "ORGANIZATION", target_id: "org-1", feature: "today_screen", enabled: true },
    ])));
  });

  it("sets and clears a branch setting, and hides business-level features for logins", async () => {
    renderWithQuery(<FeaturesPage />);
    await screen.findByRole("switch", { name: "GST dashboard" });
    fireEvent.change(screen.getByLabelText("Applies to"), { target: { value: "BRANCH:b1" } });
    const gst = screen.getByLabelText("GST dashboard");
    expect(gst).toHaveValue("on");
    fireEvent.change(gst, { target: { value: "" } });
    await waitFor(() => expect(set.mock.calls[0]).toEqual(expect.arrayContaining([
      { scope: "BRANCH", target_id: "b1", feature: "gst", enabled: null },
    ])));
    fireEvent.change(screen.getByLabelText("Applies to"), { target: { value: "USER:u1" } });
    expect(screen.queryByLabelText("UPI QR")).not.toBeInTheDocument();
  });
});

describe("featureForRoute", () => {
  it("matches a page and its children only", () => {
    expect(featureForRoute("/pickups/new")).toBe("pickups");
    expect(featureForRoute("/payments")).toBe("purchases");
    expect(featureForRoute("/pickups-other")).toBeUndefined();
    expect(featureForRoute("/jobs")).toBeUndefined();
  });
});
