import useSWR from "swr";
import { cn } from "@/lib/utils";
import ActivityIndicator from "@/components/indicators/activity-indicator";

export type LoiteringStats = {
  window_hours: number;
  total: number;
  by_alert_level: {
    info: number;
    elevated: number;
    critical: number;
  };
  by_camera: { camera: string; count: number }[];
  by_zone: { zone: string; count: number }[];
  by_identity?: { identity: string; count: number }[];
  hourly: { hour: number; count: number }[];
  avg_risk_score: number | null;
  avg_dwell_seconds: number | null;
  after_hours_count: number;
  adaptive_busy_count?: number;
};

type LoiteringAnalyticsStripProps = {
  className?: string;
  hours?: number;
};

export default function LoiteringAnalyticsStrip({
  className,
  hours = 24,
}: LoiteringAnalyticsStripProps) {
  const { data, isLoading } = useSWR<LoiteringStats>(
    ["loitering/stats", { hours }],
    { refreshInterval: 30000, revalidateOnFocus: true },
  );

  if (isLoading && !data) {
    return (
      <div className={cn("flex h-12 items-center justify-center", className)}>
        <ActivityIndicator className="size-4" />
      </div>
    );
  }

  if (!data) {
    return null;
  }

  const maxHour = Math.max(1, ...data.hourly.map((h) => h.count));
  const topCameras = data.by_camera.slice(0, 3);
  const topZones = data.by_zone.slice(0, 3);

  return (
    <div
      className={cn(
        "mx-1 mb-2 grid gap-3 rounded-lg border border-secondary bg-background_alt/60 p-3 md:mx-2 md:grid-cols-4",
        className,
      )}
    >
      <div className="space-y-1">
        <div className="text-xs text-muted-foreground">
          Loitering · last {data.window_hours}h
        </div>
        <div className="text-2xl font-semibold tabular-nums">{data.total}</div>
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="rounded bg-sky-600/20 px-1.5 py-0.5 text-sky-400">
            info {data.by_alert_level.info}
          </span>
          <span className="rounded bg-amber-600/20 px-1.5 py-0.5 text-amber-400">
            elevated {data.by_alert_level.elevated}
          </span>
          <span className="rounded bg-red-700/20 px-1.5 py-0.5 text-red-400">
            critical {data.by_alert_level.critical}
          </span>
        </div>
      </div>

      <div className="space-y-1">
        <div className="text-xs text-muted-foreground">Risk / Dwell</div>
        <div className="text-sm">
          Avg risk{" "}
          <span className="font-semibold tabular-nums">
            {data.avg_risk_score != null
              ? `${Math.round(data.avg_risk_score * 100)}%`
              : "—"}
          </span>
        </div>
        <div className="text-sm">
          Avg dwell{" "}
          <span className="font-semibold tabular-nums">
            {data.avg_dwell_seconds != null
              ? `${Math.round(data.avg_dwell_seconds)}s`
              : "—"}
          </span>
        </div>
        <div className="text-xs text-muted-foreground">
          After hours · {data.after_hours_count}
        </div>
      </div>

      <div className="space-y-1">
        <div className="text-xs text-muted-foreground">Hot cameras</div>
        {topCameras.length === 0 ? (
          <div className="text-sm text-muted-foreground">No events yet</div>
        ) : (
          topCameras.map((c) => (
            <div
              key={c.camera}
              className="flex items-center justify-between text-sm"
            >
              <span className="truncate pr-2">{c.camera}</span>
              <span className="tabular-nums text-muted-foreground">{c.count}</span>
            </div>
          ))
        )}
        {topZones.length > 0 && (
          <div className="pt-1 text-xs text-muted-foreground">
            Zones: {topZones.map((z) => `${z.zone} (${z.count})`).join(", ")}
          </div>
        )}
      </div>

      <div className="space-y-1">
        <div className="text-xs text-muted-foreground">Hourly activity</div>
        <div className="flex h-10 items-end gap-px">
          {data.hourly.map((h) => (
            <div
              key={h.hour}
              title={`${h.hour}:00 · ${h.count}`}
              className="flex-1 rounded-t-sm bg-severity_loitering/80"
              style={{
                height: `${Math.max(8, (h.count / maxHour) * 100)}%`,
                opacity: h.count === 0 ? 0.15 : 0.9,
              }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
