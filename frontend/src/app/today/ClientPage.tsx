"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AlarmClock, IndianRupee, MessageCircle, PackageCheck, PackageX, Wallet } from "lucide-react";
import { AppLayout, Header } from "@/components/layout/Layout";
import { PageShell } from "@/components/shell";
import { Alert, Button, Card, LoadingState } from "@/components/ui";
import { ProtectedRoute, useAuth } from "@/context/AuthContext";
import { reportsApi } from "@/lib/api";
import type { TodayJob, TodayOwed } from "@/types";

const money = (value: string | number) =>
  `₹${Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const days = (count: number) => `${count} day${count === 1 ? "" : "s"}`;

/** A WhatsApp link with the message filled in, or null if the number is unusable. */
export function whatsappLink(mobile: string, message: string): string | null {
  const digits = mobile.replace(/\D/g, "").replace(/^0+/, "");
  const number = digits.length === 10 ? `91${digits}` : digits;
  if (number.length < 11 || number.length > 15) return null;
  return `https://wa.me/${number}?text=${encodeURIComponent(message)}`;
}

export default function TodayPage() {
  return (
    <ProtectedRoute requiredPermission="canViewReports">
      <AppLayout>
        <TodayContent />
      </AppLayout>
    </ProtectedRoute>
  );
}

function TodayContent() {
  const { currentBranch } = useAuth();
  const shop = currentBranch?.name ?? "our service center";
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["today", currentBranch?.id],
    queryFn: () => reportsApi.getToday(),
    enabled: Boolean(currentBranch),
    refetchInterval: 5 * 60_000,
  });

  const date = data
    ? new Date(`${data.date}T00:00:00`).toLocaleDateString("en-IN", {
        weekday: "long", day: "numeric", month: "long",
      })
    : "";

  return (
    <>
      <Header title="Today" subtitle={[date, currentBranch?.name].filter(Boolean).join(" · ")} />
      <PageShell width="fluid" className="space-y-5">
        {isError ? (
          <Alert variant="error" title="Could not load today's figures">
            <Button size="sm" variant="secondary" onClick={() => refetch()}>Try again</Button>
          </Alert>
        ) : isLoading || !data ? (
          <LoadingState message="Loading today…" />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              {data.money && (
                <Figure label="Received today" value={money(data.money.received)}
                  note={data.money.spent !== null ? `Spent ${money(data.money.spent)}` : undefined} />
              )}
              {data.owed && (
                <Figure label="Customers owe" value={money(data.owed.total)}
                  note={`${data.owed.count} unpaid invoice${data.owed.count === 1 ? "" : "s"}`} />
              )}
              {data.jobs && (
                <>
                  <Figure label="Jobs received today" value={data.jobs.received} />
                  <Figure label="Delivered today" value={data.jobs.delivered} />
                </>
              )}
            </div>

            <div className="grid gap-5 lg:grid-cols-2">
              {data.late && (
                <Section title="Late jobs" icon={<AlarmClock className="h-5 w-5 text-red-600" />}
                  count={data.late.count} shown={data.late.items.length} empty="Nothing is late.">
                  {data.late.items.map((job) => (
                    <JobRow key={job.id} job={job} note={`${days(job.days)} late`}
                      detail={job.technician ?? "No technician"} />
                  ))}
                </Section>
              )}
              {data.waiting && (
                <Section title="Ready, not collected" icon={<PackageCheck className="h-5 w-5 text-emerald-600" />}
                  count={data.waiting.count} shown={data.waiting.items.length} empty="Nothing is waiting."
                  hint={data.waiting.over_week ? `${data.waiting.over_week} waiting a week or more` : undefined}>
                  {data.waiting.items.map((job) => (
                    <JobRow key={job.id} job={job} note={job.days ? days(job.days) : "Today"}
                      detail={job.customer_mobile}
                      message={`Hello ${job.customer_name}, your ${job.item} (job ${job.job_number}) is ready. Please collect it from ${shop}.`} />
                  ))}
                </Section>
              )}
              {data.owed && (
                <Section title="Money owed" icon={<IndianRupee className="h-5 w-5 text-amber-600" />}
                  count={data.owed.count} shown={data.owed.items.length} empty="Everyone has paid.">
                  {data.owed.items.map((invoice) => <OwedRow key={invoice.id} invoice={invoice} shop={shop} />)}
                </Section>
              )}
              {data.money && (
                <Section title="Received today by method" icon={<Wallet className="h-5 w-5 text-primary-600" />}
                  count={data.money.methods.length} shown={data.money.methods.length} empty="No payments yet today.">
                  {data.money.methods.map((method) => (
                    <li key={method.name} className="flex justify-between gap-4 p-4 text-sm">
                      <span>{method.name} <span className="text-neutral-500">({method.payments})</span></span>
                      <span className="font-semibold">{money(method.total)}</span>
                    </li>
                  ))}
                </Section>
              )}
              {data.low_stock && (
                <Section title="Low stock" icon={<PackageX className="h-5 w-5 text-red-600" />}
                  count={data.low_stock.count} shown={data.low_stock.items.length} empty="Stock is fine.">
                  {data.low_stock.items.map((item) => (
                    <li key={item.id} className="flex justify-between gap-4 p-4 text-sm">
                      <span className="min-w-0 truncate">{item.name}</span>
                      <span className="shrink-0 font-semibold">{item.quantity} left</span>
                    </li>
                  ))}
                </Section>
              )}
            </div>
          </>
        )}
      </PageShell>
    </>
  );
}

function Figure({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <Card padding="md">
      <p className="text-sm text-neutral-500 dark:text-neutral-400">{label}</p>
      <p className="mt-1 text-xl font-bold text-neutral-900 dark:text-neutral-50 sm:text-2xl">{value}</p>
      {note && <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">{note}</p>}
    </Card>
  );
}

function Section({ title, icon, count, shown, hint, empty, children }: {
  title: string; icon: React.ReactNode; count: number; shown: number; hint?: string;
  empty: string; children: React.ReactNode;
}) {
  return (
    <Card padding="none">
      <div className="flex items-center gap-2 border-b border-neutral-100 p-4 dark:border-slate-700">
        {icon}
        <h2 className="font-semibold text-neutral-900 dark:text-neutral-50">{title}</h2>
        <span className="ml-auto text-sm text-neutral-500 dark:text-neutral-400">
          {hint ?? (count > shown ? `Oldest ${shown} of ${count}` : count || "")}
        </span>
      </div>
      {count ? (
        <ul className="divide-y divide-neutral-100 text-neutral-800 dark:divide-slate-700 dark:text-neutral-200">
          {children}
        </ul>
      ) : (
        <p className="p-4 text-sm text-neutral-500 dark:text-neutral-400">{empty}</p>
      )}
    </Card>
  );
}

function WhatsAppButton({ mobile, name, message }: { mobile: string; name: string; message: string }) {
  const href = whatsappLink(mobile, message);
  if (!href) return null;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" aria-label={`WhatsApp ${name}`}
      title="Open WhatsApp with a message ready to send"
      className="flex min-h-11 min-w-11 items-center justify-center rounded-lg text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-500/10">
      <MessageCircle className="h-5 w-5" />
    </a>
  );
}

function JobRow({ job, note, detail, message }: {
  job: TodayJob; note: string; detail: string; message?: string;
}) {
  return (
    <li className="flex items-center gap-3 p-4 text-sm">
      <Link href={`/jobs/${job.id}`} className="min-w-0 flex-1 hover:underline">
        <p className="truncate font-semibold">{job.item} · {job.customer_name}</p>
        <p className="truncate text-neutral-500 dark:text-neutral-400">{job.job_number} · {detail}</p>
      </Link>
      <span className="shrink-0 font-semibold">{note}</span>
      {message && <WhatsAppButton mobile={job.customer_mobile} name={job.customer_name} message={message} />}
    </li>
  );
}

function OwedRow({ invoice, shop }: { invoice: TodayOwed; shop: string }) {
  return (
    <li className="flex items-center gap-3 p-4 text-sm">
      <Link href={`/billing/${invoice.id}`} className="min-w-0 flex-1 hover:underline">
        <p className="truncate font-semibold">{invoice.customer_name}</p>
        <p className="truncate text-neutral-500 dark:text-neutral-400">
          {invoice.invoice_number} · {invoice.days ? `${days(invoice.days)} old` : "Today"}
        </p>
      </Link>
      <span className="shrink-0 font-semibold">{money(invoice.due)}</span>
      <WhatsAppButton mobile={invoice.customer_mobile} name={invoice.customer_name}
        message={`Hello ${invoice.customer_name}, ${money(invoice.due)} is due on invoice ${invoice.invoice_number} from ${shop}. Please pay when convenient. Thank you.`} />
    </li>
  );
}
