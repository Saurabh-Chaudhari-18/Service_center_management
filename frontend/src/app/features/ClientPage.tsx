"use client";

import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AppLayout, Header } from "@/components/layout/Layout";
import { PageShell } from "@/components/shell";
import { Alert, Card, LoadingState, Select, Switch } from "@/components/ui";
import { ProtectedRoute } from "@/context/AuthContext";
import { useToast } from "@/context/ToastContext";
import { featuresApi, organizationsApi } from "@/lib/api";
import type { FeatureInfo, FeatureScope, FeatureTarget } from "@/types";

export default function FeaturesPage() {
  return (
    <ProtectedRoute requiredRoles={["SUPER_ADMIN"]}>
      <AppLayout>
        <Header title="Feature Control" subtitle="Choose what each business, branch or login can use" />
        <PageShell className="space-y-5">
          <FeatureControl />
        </PageShell>
      </AppLayout>
    </ProtectedRoute>
  );
}

function FeatureControl() {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [organizationId, setOrganizationId] = React.useState("");
  const [targetValue, setTargetValue] = React.useState("ORGANIZATION");

  const organizations = useQuery({ queryKey: ["organizations"], queryFn: organizationsApi.list });
  const list = organizations.data?.results ?? [];
  const selected = organizationId || list[0]?.id || "";

  const { data, isError } = useQuery({
    queryKey: ["feature-switches", selected],
    queryFn: () => featuresApi.get(selected),
    enabled: Boolean(selected),
  });

  const save = useMutation({
    mutationFn: featuresApi.set,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["feature-switches"] });
      toast.success("Saved");
    },
    onError: (error: Error) => toast.error(error.message || "Could not save the change"),
  });

  if (organizations.isLoading) return <LoadingState message="Loading businesses…" />;
  if (organizations.isError || isError) return <Alert variant="error">Could not load the features.</Alert>;
  if (!selected) return <Alert variant="info">Add a business first.</Alert>;

  const [scope, targetId] = targetValue.split(":") as [FeatureScope, string | undefined];
  const target: FeatureTarget | undefined = !data
    ? undefined
    : scope === "BRANCH"
      ? data.branches.find((branch) => branch.id === targetId)
      : scope === "USER"
        ? data.users.find((user) => user.id === targetId)
        : data.organization;

  return (
    <>
      <Card>
        <div className="grid gap-4 sm:grid-cols-2">
          <Select
            label="Business"
            value={selected}
            onChange={(event) => {
              setOrganizationId(event.target.value);
              setTargetValue("ORGANIZATION");
            }}
            options={list.map((organization) => ({ value: organization.id, label: organization.name }))}
          />
          <Select
            label="Applies to"
            value={targetValue}
            onChange={(event) => setTargetValue(event.target.value)}
            options={[
              { value: "ORGANIZATION", label: "Whole business" },
              ...(data?.branches ?? []).map((branch) => ({
                value: `BRANCH:${branch.id}`, label: `Branch: ${branch.name}`,
              })),
              ...(data?.users ?? []).map((user) => ({
                value: `USER:${user.id}`, label: `Login: ${user.name} (${user.role})`,
              })),
            ]}
          />
        </div>
        <p className="mt-3 text-sm text-neutral-500 dark:text-neutral-400">
          A login&apos;s own setting is used first, then its branch, then the whole business. People
          see a change after they reload the page.
        </p>
      </Card>

      {!data || !target ? (
        <LoadingState message="Loading features…" />
      ) : (
        <Card padding="none">
          <ul className="divide-y divide-neutral-100 dark:divide-slate-700">
            {data.features
              .filter((feature) => scope !== "USER" || feature.per_user)
              .map((feature) => (
                <FeatureRow
                  key={feature.key}
                  feature={feature}
                  requires={data.features.find((other) => other.key === feature.requires)?.name}
                  value={target.switches[feature.key]}
                  business={scope === "ORGANIZATION"}
                  overrides={
                    scope === "ORGANIZATION"
                      ? [...data.branches, ...data.users].filter((other) => feature.key in other.switches)
                      : []
                  }
                  disabled={save.isPending}
                  onChange={(enabled) =>
                    save.mutate({ scope, target_id: target.id, feature: feature.key, enabled })
                  }
                />
              ))}
          </ul>
        </Card>
      )}
      <p className="text-sm text-neutral-500 dark:text-neutral-400">
        Job cards, customers, billing, branches and staff are always on, because everything else
        depends on them.
      </p>
    </>
  );
}

function FeatureRow({ feature, requires, value, business, overrides, disabled, onChange }: {
  feature: FeatureInfo;
  requires?: string;
  value: boolean | undefined;
  business: boolean;
  overrides: FeatureTarget[];
  disabled: boolean;
  onChange: (enabled: boolean | null) => void;
}) {
  return (
    <li className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <p className="font-semibold text-neutral-900 dark:text-neutral-50">{feature.name}</p>
        <p className="text-sm text-neutral-500 dark:text-neutral-400">{feature.description}</p>
        {requires && (
          <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">Only works when {requires} is on.</p>
        )}
        {overrides.length > 0 && (
          <p className="mt-1 text-xs font-medium text-amber-700 dark:text-amber-400">
            Set separately for:{" "}
            {overrides.map((o) => `${o.name} (${o.switches[feature.key] ? "on" : "off"})`).join(", ")}
          </p>
        )}
      </div>
      {business ? (
        <Switch
          label={<span className="sr-only">{feature.name}</span>}
          disabled={disabled}
          checked={value ?? feature.default}
          onChange={(event) => onChange(event.target.checked)}
        />
      ) : (
        <div className="w-full shrink-0 sm:w-48">
          <Select
            aria-label={feature.name}
            disabled={disabled}
            value={value === undefined ? "" : value ? "on" : "off"}
            onChange={(event) => onChange(event.target.value === "" ? null : event.target.value === "on")}
            options={[
              { value: "", label: "No separate setting" },
              { value: "on", label: "On" },
              { value: "off", label: "Off" },
            ]}
          />
        </div>
      )}
    </li>
  );
}
