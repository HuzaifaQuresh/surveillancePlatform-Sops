export type SOPSeverity = "info" | "elevated" | "high" | "critical";

export type SOPCategory =
  | "intrusion"
  | "loitering"
  | "occupancy"
  | "access_control"
  | "lpr"
  | "theft"
  | "abandoned"
  | "general";

export interface SOPActions {
  trigger_alert: boolean;
  ui_badge_color: string;
  widen_bbox: boolean;
  webhook?: string;
}

export interface SOPDefinition {
  sop_id: string;
  title: string;
  description?: string;
  category: SOPCategory;
  severity: SOPSeverity;
  enabled: boolean;
  module_engine: string;
  module?: string;
  parameters: Record<string, unknown>;
  actions: SOPActions;
  filepath?: string;
}

export interface SOPMatchEvent {
  sop_id: string;
  title: string;
  category: SOPCategory;
  severity: SOPSeverity;
  camera: string;
  zone: string;
  actions: SOPActions;
  timestamp?: number;
}
