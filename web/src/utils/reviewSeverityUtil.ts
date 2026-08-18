import { ReviewSeverity } from "@/types/review";

export function getReviewSeverityColorClass(severity: ReviewSeverity): string {
  switch (severity) {
    case "alert":
      return "fill-severity_alert text-severity_alert";
    case "intrusion":
      return "fill-severity_intrusion text-severity_intrusion";
    case "loitering":
      return "fill-severity_loitering text-severity_loitering";
    case "abandoned":
      return "fill-severity_abandoned text-severity_abandoned";
    case "theft":
      return "fill-severity_theft text-severity_theft";
    case "detection":
      return "fill-severity_detection text-severity_detection";
    case "significant_motion":
      return "fill-severity_significant_motion text-severity_significant_motion";
    default:
      return "fill-severity_detection text-severity_detection";
  }
}

export function mapReviewSeverityToTimelineLevel(severity: string): number {
  switch (severity) {
    case "significant_motion":
      return 1;
    case "detection":
      return 2;
    case "alert":
      return 3;
    case "intrusion":
      return 4;
    case "loitering":
      return 5;
    case "abandoned":
      return 6;
    case "theft":
      return 7;
    case "fire":
    case "fire_smoke":
      return 6;
    default:
      return 0;
  }
}
