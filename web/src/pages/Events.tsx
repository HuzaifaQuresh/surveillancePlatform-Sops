import ActivityIndicator from "@/components/indicators/activity-indicator";
import useApiFilter from "@/hooks/use-api-filter";
import { useCameraPreviews } from "@/hooks/use-camera-previews";
import { useTimezone } from "@/hooks/use-date-utils";
import { useOverlayState, useSearchEffect } from "@/hooks/use-overlay-state";
import { useUserPersistence } from "@/hooks/use-user-persistence";
import { FrigateConfig } from "@/types/frigateConfig";
import { RecordingStartingPoint } from "@/types/record";
import {
  RecordingsSummary,
  REVIEW_PADDING,
  ReviewFilter,
  ReviewSegment,
  ReviewSeverity,
  ReviewSummary,
  SegmentedReviewData,
} from "@/types/review";
import { TimelineType } from "@/types/timeline";
import {
  getBeginningOfDayTimestamp,
  getEndOfDayTimestamp,
} from "@/utils/dateUtil";
import EventView from "@/views/events/EventView";
import { RecordingView } from "@/views/recording/RecordingView";
import axios from "axios";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import useSWR from "swr";
import { useLocation, useNavigate } from "react-router-dom";

/**
 * Severity-native review pages:
 *   /review     → object alerts only
 *   /intrusion  → intrusion only
 *   /loitering  → loitering only
 *   /abandoned  → abandoned only
 *   /theft      → theft only
 *
 * Dedicated routes lock their severity so tabs never mix or swap lanes.
 */
export default function Events({
  defaultSeverity = "alert",
}: {
  defaultSeverity?: ReviewSeverity;
}) {
  const { t } = useTranslation(["views/events"]);
  const location = useLocation();
  const navigate = useNavigate();

  const { data: config } = useSWR<FrigateConfig>("config", {
    revalidateOnFocus: false,
  });
  const timezone = useTimezone(config);

  const routeSeverity = useMemo<ReviewSeverity | null>(() => {
    if (location.pathname === "/intrusion") {
      return "intrusion";
    }
    if (location.pathname === "/loitering") {
      return "loitering";
    }
    if (location.pathname === "/abandoned") {
      return "abandoned";
    }
    if (location.pathname === "/theft") {
      return "theft";
    }
    if (location.pathname === "/review") {
      return null; // allow detection / motion via query on /review
    }
    return defaultSeverity;
  }, [location.pathname, defaultSeverity]);

  const [severity, setSeverity] = useOverlayState<ReviewSeverity>(
    "severity",
    defaultSeverity,
  );

  // Dedicated behavior routes own their severity — never nest under alert.
  useEffect(() => {
    if (!routeSeverity) {
      return;
    }
    if (severity !== routeSeverity) {
      setSeverity(routeSeverity, true);
    }
  }, [routeSeverity, severity, setSeverity]);

  // Legacy deep-links only: /review?severity=intrusion|loitering|abandoned|theft → dedicated routes
  useEffect(() => {
    if (location.pathname !== "/review") {
      return;
    }
    const q = new URLSearchParams(location.search).get("severity");
    if (q === "intrusion") {
      navigate("/intrusion", { replace: true });
    } else if (q === "loitering") {
      navigate("/loitering", { replace: true });
    } else if (q === "abandoned") {
      navigate("/abandoned", { replace: true });
    } else if (q === "theft") {
      navigate("/theft", { replace: true });
    }
  }, [location.pathname, location.search, navigate]);

  const activeSeverity = routeSeverity ?? severity ?? defaultSeverity;

  const [showReviewed, setShowReviewed] = useUserPersistence(
    "showReviewed",
    false,
  );

  const [recording, setRecording] = useOverlayState<RecordingStartingPoint>(
    "recording",
    undefined,
    false,
  );

  const [notificationTab, setNotificationTab] =
    useState<TimelineType>("timeline");

  useSearchEffect("tab", (tab: string) => {
    if (tab === "timeline" || tab === "events" || tab === "detail") {
      setNotificationTab(tab as TimelineType);
    }
    return true;
  });

  useSearchEffect("id", (reviewId: string) => {
    axios
      .get(`review/${reviewId}`)
      .then((resp) => {
        if (resp.status == 200 && resp.data) {
          const startTime = resp.data.start_time - REVIEW_PADDING;
          const date = new Date(startTime * 1000);
          const segSeverity = resp.data.severity as ReviewSeverity;

          // Land on the correct dedicated route for the segment.
          if (segSeverity === "intrusion" && location.pathname !== "/intrusion") {
            navigate(`/intrusion?id=${reviewId}`, { replace: true });
            return;
          }
          if (segSeverity === "loitering" && location.pathname !== "/loitering") {
            navigate(`/loitering?id=${reviewId}`, { replace: true });
            return;
          }
          if (segSeverity === "abandoned" && location.pathname !== "/abandoned") {
            navigate(`/abandoned?id=${reviewId}`, { replace: true });
            return;
          }
          if (segSeverity === "theft" && location.pathname !== "/theft") {
            navigate(`/theft?id=${reviewId}`, { replace: true });
            return;
          }

          setReviewFilter({
            after: getBeginningOfDayTimestamp(date),
            before: getEndOfDayTimestamp(date),
          });
          setRecording(
            {
              camera: resp.data.camera,
              startTime,
              severity: segSeverity,
              // Intrusion / loitering / abandoned / theft open Detail story (not generic timeline).
              timelineType:
                segSeverity === "intrusion" ||
                segSeverity === "loitering" ||
                segSeverity === "abandoned" ||
                segSeverity === "theft"
                  ? "detail"
                  : notificationTab,
            },
            true,
          );
        }
      })
      .catch(() => {});

    return true;
  });

  const [startTime, setStartTime] = useState<number>();

  useEffect(() => {
    if (recording) {
      document.title = t("recordings.documentTitle");
    } else {
      document.title = t("documentTitle");
    }
  }, [recording, activeSeverity, t]);

  const [reviewFilter, setReviewFilter, reviewSearchParams] =
    useApiFilter<ReviewFilter>();

  useSearchEffect("cameras", (cameras: string) => {
    setReviewFilter({
      ...reviewFilter,
      cameras: cameras.includes(",") ? cameras.split(",") : [cameras],
    });
    return true;
  });

  useSearchEffect("labels", (labels: string) => {
    setReviewFilter({
      ...reviewFilter,
      labels: labels.includes(",") ? labels.split(",") : [labels],
    });
    return true;
  });

  useSearchEffect("zones", (zones: string) => {
    setReviewFilter({
      ...reviewFilter,
      zones: zones.includes(",") ? zones.split(",") : [zones],
    });
    return true;
  });

  useSearchEffect("group", (reviewGroup) => {
    if (config && reviewGroup && reviewGroup != "default") {
      const group = config.camera_groups[reviewGroup];
      const isBirdseyeOnly =
        group.cameras.length == 1 && group.cameras[0] == "birdseye";

      if (group && !isBirdseyeOnly) {
        setReviewFilter({
          ...reviewFilter,
          cameras: group.cameras,
        });
      }

      return true;
    }

    return false;
  });

  const onUpdateFilter = useCallback(
    (newFilter: ReviewFilter) => {
      setReviewFilter(newFilter);

      if (recording != undefined && newFilter.after != undefined) {
        setRecording({ ...recording, startTime: newFilter.after }, true);
      }
    },
    [recording, setRecording, setReviewFilter],
  );

  const [beforeTs, setBeforeTs] = useState(Math.ceil(Date.now() / 1000));
  const last24Hours = useMemo(() => {
    return { before: beforeTs, after: getHoursAgo(24) };
  }, [beforeTs]);
  const selectedTimeRange = useMemo(() => {
    if (reviewSearchParams["after"] == undefined) {
      return last24Hours;
    }

    return {
      before: Math.ceil(reviewSearchParams["before"]),
      after: Math.floor(reviewSearchParams["after"]),
    };
  }, [last24Hours, reviewSearchParams]);

  useEffect(() => {
    if (recording) {
      return;
    }

    const now = Date.now() / 1000;

    if (now - beforeTs > 60) {
      setBeforeTs(now);
    }

    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSeverity]);

  const reviewSegmentFetcher = useCallback((key: Array<string> | string) => {
    const [path, params] = Array.isArray(key) ? key : [key, undefined];
    return axios.get(path, { params }).then((res) => res.data);
  }, []);

  // Fetch exactly the active lane — never a mixed alert+intrusion+loitering page.
  const getKey = useCallback(() => {
    const params: Record<string, unknown> = {
      cameras: reviewSearchParams["cameras"],
      labels: reviewSearchParams["labels"],
      zones: reviewSearchParams["zones"],
      reviewed: 1,
      before: reviewSearchParams["before"] || last24Hours.before,
      after: reviewSearchParams["after"] || last24Hours.after,
      severity: activeSeverity,
    };
    return ["review", params];
  }, [reviewSearchParams, last24Hours, activeSeverity]);

  const { data: reviews, mutate: updateSegments } = useSWR<ReviewSegment[]>(
    getKey,
    reviewSegmentFetcher,
    {
      revalidateOnFocus: false,
      revalidateOnReconnect: false,
    },
  );

  const reviewItems = useMemo<SegmentedReviewData>(() => {
    if (!reviews) {
      return undefined;
    }

    const all: ReviewSegment[] = [];
    const alerts: ReviewSegment[] = [];
    const detections: ReviewSegment[] = [];
    const intrusions: ReviewSegment[] = [];
    const loiterings: ReviewSegment[] = [];
    const abandoneds: ReviewSegment[] = [];
    const thefts: ReviewSegment[] = [];
    const motion: ReviewSegment[] = [];

    reviews.forEach((segment) => {
      // Defense-in-depth: drop any segment that does not match the active lane.
      if (segment.severity !== activeSeverity) {
        return;
      }

      all.push(segment);

      switch (segment.severity) {
        case "alert":
          alerts.push(segment);
          break;
        case "detection":
          detections.push(segment);
          break;
        case "intrusion":
          intrusions.push(segment);
          break;
        case "loitering":
          loiterings.push(segment);
          break;
        case "abandoned":
          abandoneds.push(segment);
          break;
        case "theft":
          thefts.push(segment);
          break;
        default:
          motion.push(segment);
          break;
      }
    });

    return {
      all: all,
      alert: alerts,
      detection: detections,
      intrusion: intrusions,
      loitering: loiterings,
      abandoned: abandoneds,
      theft: thefts,
      significant_motion: motion,
    };
  }, [reviews, activeSeverity]);

  const currentItems = useMemo(() => {
    if (!reviewItems) {
      return null;
    }

    const current = reviewFilter?.showAll
      ? reviewItems.all
      : reviewItems[activeSeverity];

    if (!current || current.length == 0) {
      return [];
    }

    if (!showReviewed) {
      return current.filter((seg) => !seg.has_been_reviewed);
    }

    return current;
  }, [activeSeverity, reviewFilter, showReviewed, reviewItems]);

  const { data: reviewSummary, mutate: updateSummary } = useSWR<ReviewSummary>(
    [
      "review/summary",
      {
        timezone: timezone,
        cameras: reviewSearchParams["cameras"] ?? null,
        labels: reviewSearchParams["labels"] ?? null,
        zones: reviewSearchParams["zones"] ?? null,
      },
    ],
    {
      revalidateOnFocus: true,
      refreshInterval: 30000,
      revalidateOnReconnect: false,
    },
  );

  const reloadData = useCallback(() => {
    setBeforeTs(Date.now() / 1000);
    updateSummary();
  }, [updateSummary]);

  const { data: recordingsSummary } = useSWR<RecordingsSummary>([
    "recordings/summary",
    {
      timezone: timezone,
      cameras: reviewSearchParams["cameras"] ?? null,
    },
  ]);

  const previewTimes = useMemo(() => {
    const startDate = new Date(selectedTimeRange.after * 1000);
    startDate.setUTCMinutes(0, 0, 0);

    const endDate = new Date(selectedTimeRange.before * 1000);
    endDate.setHours(endDate.getHours() + 1, 0, 0, 0);

    return {
      after: startDate.getTime() / 1000,
      before: endDate.getTime() / 1000,
    };
  }, [selectedTimeRange]);

  const allPreviews = useCameraPreviews(
    previewTimes ?? { after: 0, before: 0 },
    {
      fetchPreviews: previewTimes != undefined,
    },
  );

  const markAllItemsAsReviewed = useCallback(
    async (currentItems: ReviewSegment[]) => {
      if (currentItems.length == 0) {
        return;
      }

      const severity = currentItems[0].severity;
      updateSegments(
        (data: ReviewSegment[] | undefined) => {
          if (!data) {
            return data;
          }

          const newData = [...data];

          newData.forEach((seg) => {
            if (seg.end_time && seg.severity == severity) {
              seg.has_been_reviewed = true;
            }
          });

          return newData;
        },
        { revalidate: false, populateCache: true },
      );

      const itemsToMarkReviewed = currentItems
        ?.filter((seg) => seg.end_time)
        ?.map((seg) => seg.id);

      if (itemsToMarkReviewed.length > 0) {
        await axios.post(`reviews/viewed`, {
          ids: itemsToMarkReviewed,
          reviewed: true,
        });
        reloadData();
      }
    },
    [reloadData, updateSegments],
  );

  const markItemAsReviewed = useCallback(
    async (review: ReviewSegment) => {
      const resp = await axios.post(`reviews/viewed`, {
        ids: [review.id],
        reviewed: true,
      });

      if (resp.status == 200) {
        updateSegments(
          (data: ReviewSegment[] | undefined) => {
            if (!data) {
              return data;
            }

            const reviewIndex = data.findIndex((item) => item.id == review.id);
            if (reviewIndex == -1) {
              return data;
            }

            const newData = [
              ...data.slice(0, reviewIndex),
              { ...data[reviewIndex], has_been_reviewed: true },
              ...data.slice(reviewIndex + 1),
            ];

            return newData;
          },
          { revalidate: false, populateCache: true },
        );

        updateSummary(
          (data: ReviewSummary | undefined) => {
            if (!data) {
              return data;
            }

            const day = new Date(review.start_time * 1000);
            const today = new Date();
            today.setHours(0, 0, 0, 0);

            let key;
            if (day.getTime() > today.getTime()) {
              key = "last24Hours";
            } else {
              key = `${day.getFullYear()}-${("0" + (day.getMonth() + 1)).slice(-2)}-${("0" + day.getDate()).slice(-2)}`;
            }

            if (!Object.keys(data).includes(key)) {
              return data;
            }

            const item = data[key];
            return {
              ...data,
              [key]: {
                ...item,
                reviewed_alert:
                  review.severity == "alert"
                    ? item.reviewed_alert + 1
                    : item.reviewed_alert,
                reviewed_detection:
                  review.severity == "detection"
                    ? item.reviewed_detection + 1
                    : item.reviewed_detection,
                reviewed_intrusion:
                  review.severity == "intrusion"
                    ? (item.reviewed_intrusion ?? 0) + 1
                    : (item.reviewed_intrusion ?? 0),
                reviewed_loitering:
                  review.severity == "loitering"
                    ? (item.reviewed_loitering ?? 0) + 1
                    : (item.reviewed_loitering ?? 0),
                reviewed_abandoned:
                  review.severity == "abandoned"
                    ? (item.reviewed_abandoned ?? 0) + 1
                    : (item.reviewed_abandoned ?? 0),
                reviewed_theft:
                  review.severity == "theft"
                    ? (item.reviewed_theft ?? 0) + 1
                    : (item.reviewed_theft ?? 0),
              },
            };
          },
          { revalidate: false, populateCache: true },
        );
      }
    },
    [updateSegments, updateSummary],
  );

  const selectedReviewData = useMemo(() => {
    if (!recording) {
      return undefined;
    }

    if (!config) {
      return undefined;
    }

    if (!reviews) {
      return undefined;
    }

    setStartTime(recording.startTime);
    const allCameras = reviewFilter?.cameras ?? Object.keys(config.cameras);

    return {
      camera: recording.camera,
      start_time: recording.startTime,
      allCameras: allCameras,
    };

    // previews will not update after item is selected
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recording, reviews, config, reviewFilter]);

  if (!timezone) {
    return <ActivityIndicator />;
  }

  if (recording) {
    if (selectedReviewData) {
      return (
        <RecordingView
          key={selectedTimeRange.before}
          startCamera={selectedReviewData.camera}
          startTime={selectedReviewData.start_time}
          allCameras={selectedReviewData.allCameras}
          reviewItems={reviews}
          reviewSummary={reviewSummary}
          allPreviews={allPreviews}
          timeRange={selectedTimeRange}
          filter={reviewFilter}
          updateFilter={onUpdateFilter}
          refreshData={reloadData}
        />
      );
    }
    // recording set but reviews/config still loading — never blank the page
    return <ActivityIndicator />;
  }

  return (
    <EventView
      reviewItems={reviewItems}
      currentReviewItems={currentItems}
      reviewSummary={reviewSummary}
      recordingsSummary={recordingsSummary}
      relevantPreviews={allPreviews}
      timeRange={selectedTimeRange}
      filter={reviewFilter}
      severity={activeSeverity}
      startTime={startTime}
      showReviewed={showReviewed ?? false}
      setShowReviewed={setShowReviewed}
      setSeverity={setSeverity}
      markItemAsReviewed={markItemAsReviewed}
      markAllItemsAsReviewed={markAllItemsAsReviewed}
      onOpenRecording={setRecording}
      pullLatestData={reloadData}
      updateFilter={onUpdateFilter}
    />
  );
}

function getHoursAgo(hours: number): number {
  const now = new Date();
  now.setHours(now.getHours() - hours);
  return Math.ceil(now.getTime() / 1000);
}
