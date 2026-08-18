import { useMemo, useState } from "react";
import useSWR from "swr";
import axios from "axios";
import { SOPDefinition, SOPCategory } from "@/types/sop";
import { Switch } from "@/components/ui/switch";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
  LuSearch,
  LuShieldCheck,
  LuShieldAlert,
  LuCheck,
  LuCircle,
} from "react-icons/lu";
import ActivityIndicator from "@/components/indicators/activity-indicator";
import { toast } from "sonner";

const CATEGORIES: SOPCategory[] = [
  "intrusion",
  "loitering",
  "occupancy",
  "access_control",
  "lpr",
  "theft",
  "abandoned",
];

const SEVERITY_COLORS: Record<string, string> = {
  critical: "bg-danger/20 text-danger border-danger/40",
  high: "bg-orange-500/20 text-orange-400 border-orange-500/40",
  elevated: "bg-yellow-500/20 text-yellow-400 border-yellow-500/40",
  info: "bg-blue-500/20 text-blue-400 border-blue-500/40",
};

type SopListResponse = {
  sops: SOPDefinition[];
  total: number;
  enabled?: number;
};

type ToggleResponse = {
  status: string;
  sop_id: string;
  enabled: boolean;
  sop?: SOPDefinition;
  message?: string;
};

function parseEnabled(value: unknown): boolean {
  if (value === true || value === 1) {
    return true;
  }
  if (value === false || value === 0 || value == null) {
    return false;
  }
  if (typeof value === "string") {
    const text = value.trim().toLowerCase();
    if (["false", "no", "off", "0", ""].includes(text)) {
      return false;
    }
    if (["true", "yes", "on", "1"].includes(text)) {
      return true;
    }
  }
  return Boolean(value);
}

function normalizeSop(sop: SOPDefinition): SOPDefinition {
  return { ...sop, enabled: parseEnabled(sop.enabled) };
}

async function fetchSops(url: string): Promise<SopListResponse> {
  const response = await axios.get<SopListResponse>(url, {
    headers: { "Cache-Control": "no-cache", Pragma: "no-cache" },
    params: { _: Date.now() },
  });
  const payload = response.data;
  const sops = (payload?.sops ?? []).map(normalizeSop);
  return {
    ...payload,
    sops,
    total: payload?.total ?? sops.length,
    enabled: sops.filter((sop) => sop.enabled).length,
  };
}

export default function SopCatalogView() {
  const { data, isLoading, mutate } = useSWR<SopListResponse>(
    "sops",
    fetchSops,
    {
      refreshInterval: 4000,
      revalidateOnFocus: true,
      revalidateOnReconnect: true,
      dedupingInterval: 1000,
    },
  );

  const [search, setSearch] = useState("");
  const [selectedCategory, setSelectedCategory] = useState<string>("all");
  const [optimistic, setOptimistic] = useState<Record<string, boolean>>({});
  const [pending, setPending] = useState<Record<string, boolean>>({});

  const sops = useMemo(() => {
    if (!data?.sops) {
      return [];
    }
    return data.sops.map((sop) => ({
      ...sop,
      enabled: optimistic[sop.sop_id] ?? parseEnabled(sop.enabled),
    }));
  }, [data, optimistic]);

  const filteredSops = useMemo(() => {
    return sops.filter((sop) => {
      const haystack =
        `${sop.sop_id} ${sop.title} ${sop.description ?? ""} ${sop.category}`.toLowerCase();
      const matchesSearch = haystack.includes(search.toLowerCase());
      const matchesCategory =
        selectedCategory === "all" || sop.category === selectedCategory;
      return matchesSearch && matchesCategory;
    });
  }, [sops, search, selectedCategory]);

  const handleToggle = async (sopId: string, nextValue: boolean) => {
    setOptimistic((prev) => ({ ...prev, [sopId]: nextValue }));
    setPending((prev) => ({ ...prev, [sopId]: true }));

    try {
      const response = await axios.post<ToggleResponse>(
        `sops/${encodeURIComponent(sopId)}/toggle`,
        { enabled: nextValue },
        { headers: { "Cache-Control": "no-cache" } },
      );
      const updated = response.data?.sop
        ? normalizeSop(response.data.sop)
        : undefined;
      const confirmed = parseEnabled(response.data?.enabled ?? nextValue);
      await mutate(
        (current) => {
          if (!current?.sops) {
            return current;
          }
          const nextSops = current.sops.map((sop) =>
            sop.sop_id === sopId
              ? { ...sop, ...(updated ?? {}), enabled: confirmed }
              : sop,
          );
          return {
            ...current,
            sops: nextSops,
            enabled: nextSops.filter((sop) => sop.enabled).length,
          };
        },
        { revalidate: true, populateCache: true },
      );
      toast.success(
        response.data?.message ??
          `SOP ${sopId} ${confirmed ? "enabled" : "disabled"}`,
      );
    } catch (err) {
      await mutate();
      const detail =
        axios.isAxiosError(err) && err.response?.data
          ? typeof err.response.data === "string"
            ? err.response.data
            : err.response.data.detail || err.message
          : "Request failed";
      toast.error(`Failed to update SOP ${sopId}: ${detail}`);
    } finally {
      setOptimistic((prev) => {
        const next = { ...prev };
        delete next[sopId];
        return next;
      });
      setPending((prev) => {
        const next = { ...prev };
        delete next[sopId];
        return next;
      });
    }
  };

  if (isLoading) {
    return (
      <div className="flex h-40 w-full items-center justify-center">
        <ActivityIndicator />
      </div>
    );
  }

  return (
    <div className="flex w-full flex-col space-y-4 p-4">
      <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
        <div>
          <h2 className="flex items-center gap-2 text-xl font-bold">
            <LuShieldCheck className="text-selected" /> SOP Rule Management
          </h2>
          <p className="text-xs text-muted-foreground">
            Live catalog from config/sops/&lt;module&gt;/*.yaml. Toggle here
            writes enabled: in the YAML; editing the YAML updates this page
            within a few seconds.
          </p>
        </div>
        <Badge variant="outline" className="font-mono text-xs">
          Active: {sops.filter((sop) => sop.enabled).length} / {sops.length}
        </Badge>
      </div>

      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div className="relative w-full md:w-72">
          <LuSearch className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
          <Input
            type="text"
            placeholder="Search by SOP ID or title..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-9 text-sm"
          />
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            onClick={() => setSelectedCategory("all")}
            className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
              selectedCategory === "all"
                ? "bg-selected text-white"
                : "bg-secondary text-secondary-foreground hover:bg-secondary/80"
            }`}
          >
            All
          </button>
          {CATEGORIES.map((cat) => (
            <button
              key={cat}
              onClick={() => setSelectedCategory(cat)}
              className={`smart-capitalize rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                selectedCategory === cat
                  ? "bg-selected text-white"
                  : "bg-secondary text-secondary-foreground hover:bg-secondary/80"
              }`}
            >
              {cat.replace("_", " ")}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
        {filteredSops.map((sop) => (
          <div
            key={sop.sop_id}
            className="flex flex-col justify-between rounded-lg border border-border bg-card p-4 transition-all hover:border-selected/50"
          >
            <div className="space-y-2">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-sm font-bold text-selected">
                    {sop.sop_id}
                  </span>
                  <Badge
                    variant="outline"
                    className={
                      SEVERITY_COLORS[sop.severity] ?? SEVERITY_COLORS.info
                    }
                  >
                    {sop.severity}
                  </Badge>
                </div>
                <div
                  className="relative z-10"
                  onClick={(event) => event.stopPropagation()}
                  onPointerDown={(event) => event.stopPropagation()}
                >
                  <Switch
                    checked={sop.enabled}
                    disabled={Boolean(pending[sop.sop_id])}
                    onCheckedChange={(checked) =>
                      handleToggle(sop.sop_id, checked)
                    }
                    aria-label={`${sop.enabled ? "Disable" : "Enable"} ${sop.sop_id}`}
                  />
                </div>
              </div>

              <h3 className="text-sm font-semibold text-card-foreground">
                {sop.title}
              </h3>
              {sop.description && (
                <p className="text-xs leading-relaxed text-muted-foreground">
                  {sop.description}
                </p>
              )}

              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                <span className="smart-capitalize">
                  Engine:{" "}
                  <span className="font-mono text-primary-variant">
                    {sop.module_engine}
                  </span>
                </span>
                <span>•</span>
                <span className="smart-capitalize">
                  Module:{" "}
                  <span className="text-primary-variant">
                    {(sop.module || sop.category).replace("_", " ")}
                  </span>
                </span>
              </div>
            </div>

            <div className="mt-4 flex items-center justify-between border-t border-border/50 pt-2.5 text-xs">
              <span className="flex items-center gap-1">
                {sop.enabled ? (
                  <>
                    <LuCheck className="size-3.5 text-success" />
                    <span className="font-medium text-success">Active Rule</span>
                  </>
                ) : (
                  <>
                    <LuCircle className="size-3.5 text-muted-foreground" />
                    <span className="text-muted-foreground">Disabled</span>
                  </>
                )}
              </span>

              <span
                className="size-2 rounded-full"
                style={{
                  backgroundColor:
                    sop.actions?.ui_badge_color ?? "rgb(239, 68, 68)",
                }}
                title={`Badge Accent: ${sop.actions?.ui_badge_color}`}
              />
            </div>
          </div>
        ))}
      </div>

      {filteredSops.length === 0 && (
        <div className="flex h-32 w-full flex-col items-center justify-center rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
          <LuShieldAlert className="mb-2 size-8 text-muted-foreground/60" />
          {sops.length === 0
            ? "No SOP YAML files found in config/sops module folders."
            : "No matching SOP rules found for search filter."}
        </div>
      )}
    </div>
  );
}
