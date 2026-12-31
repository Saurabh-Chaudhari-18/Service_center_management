/** Features the Super Admin can switch off. Keys match Backend/core/features.py. */
export type FeatureKey =
  | "today_screen"
  | "work_schedule"
  | "pickups"
  | "outsourcing"
  | "enquiries"
  | "inventory"
  | "purchases"
  | "expenses"
  | "ledger"
  | "gst"
  | "reports"
  | "customer_messages"
  | "service_reminders"
  | "upi_qr";

const ROUTES: Array<[string, FeatureKey]> = [
  ["/today", "today_screen"],
  ["/schedule", "work_schedule"],
  ["/pickups", "pickups"],
  ["/outsourcing", "outsourcing"],
  ["/enquiries", "enquiries"],
  ["/inventory", "inventory"],
  ["/suppliers", "purchases"],
  ["/purchases", "purchases"],
  ["/payments", "purchases"],
  ["/expenses", "expenses"],
  ["/ledger", "ledger"],
  ["/receipts", "ledger"],
  ["/gst", "gst"],
  ["/reports", "reports"],
];

/** The feature a page belongs to, or undefined for pages that are always on. */
export function featureForRoute(path: string | null | undefined): FeatureKey | undefined {
  return ROUTES.find(([route]) => path === route || path?.startsWith(`${route}/`))?.[1];
}
