export interface ReviewSegment {
  id: string;
  camera: string;
  severity: ReviewSeverity;
  start_time: number;
  end_time?: number;
  thumb_path: string;
  has_been_reviewed: boolean;
  data: ReviewData;
}

export type ReviewSeverity = "alert" | "detection" | "significant_motion" | "intrusion" | "loitering" | "abandoned" | "theft";

/**
 * Sub-filters inside the main Alerts dashboard (Review page).
 * "all" is a legacy alias of "alert" kept for URL backward compatibility;
 * every severity is strictly routed to its own tab.
 */
export type AlertSubTab = "all" | "alert" | "intrusion" | "loitering" | "abandoned" | "theft";

export const ALERT_DASHBOARD_SEVERITIES: ReviewSeverity[] = [
  "alert",
  "intrusion",
  "loitering",
  "abandoned",
  "theft",
];

export function getAlertDashboardItems(
  reviewItems: SegmentedReviewData,
  alertSubTab: AlertSubTab,
): ReviewSegment[] | undefined {
  if (!reviewItems) {
    return undefined;
  }

  switch (alertSubTab) {
    case "intrusion":
      return reviewItems.intrusion;
    case "loitering":
      return reviewItems.loitering;
    case "abandoned":
      return reviewItems.abandoned;
    case "theft":
      return reviewItems.theft;
    case "alert":
    case "all":
    default:
      // Strict routing: the Alerts tab only shows generic object alerts.
      // Intrusion / loitering / abandoned / theft segments live exclusively in their own tabs.
      return reviewItems.alert;
  }
}

export type ReviewData = {
  audio: string[];
  detections: string[];
  objects: string[];
  sub_labels?: string[];
  significant_motion_areas: number[];
  zones: string[];
  thumb_time?: number;
  metadata?: {
    title: string;
    scene: string;
    confidence: number;
    potential_threat_level?: number;
    other_concerns?: string[];
    // Enterprise loitering enrichment
    module?: string;
    zone?: string;
    dwell_seconds?: number;
    risk_score?: number;
    alert_level?: "info" | "elevated" | "critical";
    reason_codes?: string[];
    verified?: boolean;
    after_hours?: boolean;
    identity?: string;
    adaptive_busy?: boolean;
    loitering_object_ids?: string[];
    intrusion_object_ids?: string[];
    abandoned_object_ids?: string[];
    theft_object_ids?: string[];
    primary_object_id?: string;
    person_id?: string;
    asset_id?: string;
    asset_label?: string;
    object?: string;
    stage?: string;
    enter_time?: number;
    loitering_time?: number;
    alone_seconds?: number;
    bag_label?: string;
    status?: string;
    sop_id?: string;
    sop_title?: string;
    sop_category?: string;
    sop_severity?: string;
    ui_badge_color?: string;
    widen_bbox?: boolean;
    sops?: Array<{
      sop_id?: string;
      title?: string;
      severity?: string;
      category?: string;
    }>;
  };
};

export type SegmentedReviewData =
  | {
      all: ReviewSegment[];
      alert: ReviewSegment[];
      detection: ReviewSegment[];
      significant_motion: ReviewSegment[];
      intrusion: ReviewSegment[];
      loitering: ReviewSegment[];
      abandoned: ReviewSegment[];
      theft: ReviewSegment[];
    }
  | undefined;

export type ReviewFilter = {
  cameras?: string[];
  labels?: string[];
  zones?: string[];
  before?: number;
  after?: number;
  showAll?: boolean;
};

export type ReviewSummaryDay = {
  day: string;
  reviewed_alert: number;
  reviewed_detection: number;
  reviewed_intrusion: number;
  reviewed_loitering: number;
  reviewed_abandoned: number;
  reviewed_theft: number;
  total_alert: number;
  total_detection: number;
  total_intrusion: number;
  total_loitering: number;
  total_abandoned: number;
  total_theft: number;
};

export type ReviewSummary = {
  [day: string]: ReviewSummaryDay;
};

export type RecordingsSummary = {
  [day: string]: boolean;
};

export type MotionData = {
  start_time: number;
  motion?: number;
  audio?: number;
  camera: string;
};

export const REVIEW_PADDING = 4;

export type ReviewDetailPaneType = "overview" | "details";

export type ConsolidatedSegmentData = {
  startTime: number;
  endTime: number;
  severity: ReviewSeverity | "empty";
  reviewed: boolean;
};

export type TimelineZoomDirection = "in" | "out" | null;

export type ZoomLevel = {
  segmentDuration: number;
  timestampSpread: number;
};

export enum ThreatLevel {
  NORMAL = 0,
  NEEDS_REVIEW = 1,
  SECURITY_CONCERN = 2,
}

export const THREAT_LEVEL_LABELS: Record<ThreatLevel, string> = {
  [ThreatLevel.NORMAL]: "Normal",
  [ThreatLevel.NEEDS_REVIEW]: "Needs review",
  [ThreatLevel.SECURITY_CONCERN]: "Security concern",
};
