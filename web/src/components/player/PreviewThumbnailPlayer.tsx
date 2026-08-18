import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useApiHost } from "@/api";
import { isCurrentHour } from "@/utils/dateUtil";
import {
  ReviewSegment,
  ThreatLevel,
  THREAT_LEVEL_LABELS,
} from "@/types/review";
import { getIconForLabel } from "@/utils/iconUtil";
import TimeAgo from "../dynamic/TimeAgo";
import useSWR from "swr";
import { FrigateConfig } from "@/types/frigateConfig";
import { isIOS, isMobile, isSafari } from "react-device-detect";
import Chip from "@/components/indicators/Chip";
import { useFormattedTimestamp } from "@/hooks/use-date-utils";
import useImageLoaded from "@/hooks/use-image-loaded";
import { useSwipeable } from "react-swipeable";
import { Tooltip, TooltipContent, TooltipTrigger } from "../ui/tooltip";
import ImageLoadingIndicator from "../indicators/ImageLoadingIndicator";
import useContextMenu from "@/hooks/use-contextmenu";
import ActivityIndicator from "../indicators/activity-indicator";
import { TimeRange } from "@/types/timeline";
import { cn } from "@/lib/utils";
import { InProgressPreview, VideoPreview } from "../preview/ScrubbablePreview";
import { Preview } from "@/types/preview";
import { baseUrl } from "@/api/baseUrl";
import { useTranslation } from "react-i18next";
import { FaExclamationTriangle } from "react-icons/fa";
import { MdOutlinePersonSearch } from "react-icons/md";
import { getTranslatedLabel } from "@/utils/i18n";

type PreviewPlayerProps = {
  review: ReviewSegment;
  allPreviews?: Preview[];
  scrollLock?: boolean;
  timeRange: TimeRange;
  onTimeUpdate?: (time: number | undefined) => void;
  setReviewed: (review: ReviewSegment) => void;
  onClick: (review: ReviewSegment, ctrl: boolean, detail: boolean) => void;
};

export default function PreviewThumbnailPlayer({
  review,
  allPreviews,
  scrollLock = false,
  timeRange,
  setReviewed,
  onClick,
  onTimeUpdate,
}: PreviewPlayerProps) {
  const { t } = useTranslation(["components/player", "views/events"]);
  const apiHost = useApiHost();
  const { data: config } = useSWR<FrigateConfig>("config");
  const [imgRef, imgLoaded, onImgLoad] = useImageLoaded();

  // interaction

  const [ignoreClick, setIgnoreClick] = useState(false);
  const handleOnClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (!ignoreClick) {
        onClick(review, e.metaKey, false);
      }
    },
    [ignoreClick, review, onClick],
  );

  const handleSetReviewed = useCallback(() => {
    if (review.end_time && !review.has_been_reviewed) {
      review.has_been_reviewed = true;
      setReviewed(review);
    }
  }, [review, setReviewed]);

  const swipeHandlers = useSwipeable({
    onSwipedLeft: () => {
      setPlayback(false);
      handleSetReviewed();
    },
    onSwipedRight: () => setPlayback(true),
    preventScrollOnSwipe: true,
  });

  useContextMenu(imgRef, () => {
    onClick(review, true, false);
  });

  // playback

  // Cap absurdly long / stuck-open review segments so preview matching and
  // hover scrub use a short, playable window around the alert start.
  // Ultra-short intrusion cards (< a few seconds) still need a playable
  // window so hover video / event-clip fallback can work.
  const playbackEndTime = useMemo(() => {
    const MAX_HOVER_WINDOW = 120; // seconds
    const MIN_HOVER_WINDOW =
      review.severity === "intrusion" ||
      review.severity === "loitering" ||
      review.severity === "abandoned" ||
      review.severity === "theft"
        ? 20
        : 0;
    const rawEnd = review.end_time ?? timeRange.before;
    const minEnd = review.start_time + MIN_HOVER_WINDOW;
    return Math.min(Math.max(rawEnd, minEnd), review.start_time + MAX_HOVER_WINDOW);
  }, [review.end_time, review.start_time, review.severity, timeRange.before]);

  const relevantPreview = useMemo(() => {
    if (!allPreviews) {
      return undefined;
    }

    // Prefer the hour preview that covers the review start — never require
    // the full (possibly multi-hour) segment to fit inside one preview file.
    const covering = allPreviews.find(
      (preview) =>
        preview.camera == review.camera &&
        preview.start <= review.start_time &&
        preview.end >= review.start_time,
    );
    if (covering) {
      return covering;
    }

    // Next: first preview that starts after the review began and overlaps
    // the capped playback window.
    return allPreviews.find(
      (preview) =>
        preview.camera == review.camera &&
        preview.end >= review.start_time &&
        preview.start <= playbackEndTime,
    );
  }, [allPreviews, review.camera, review.start_time, playbackEndTime]);

  // Hover Playback

  const [hoverTimeout, setHoverTimeout] = useState<NodeJS.Timeout | null>();
  const [playback, setPlayback] = useState(false);
  const [tooltipHovering, setTooltipHovering] = useState(false);
  const playingBack = useMemo(
    () => playback && !tooltipHovering,
    [playback, tooltipHovering],
  );
  const [isHovered, setIsHovered] = useState(false);

  useEffect(() => {
    if (isHovered && scrollLock) {
      return;
    }

    if (isHovered && !tooltipHovering) {
      setHoverTimeout(
        setTimeout(() => {
          setPlayback(true);
          setHoverTimeout(null);
        }, 500),
      );
    } else {
      if (hoverTimeout) {
        clearTimeout(hoverTimeout);
      }

      setPlayback(false);

      if (onTimeUpdate) {
        onTimeUpdate(undefined);
      }
    }
    // we know that these deps are correct
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isHovered, scrollLock, tooltipHovering]);

  // date

  const formattedDate = useFormattedTimestamp(
    review.start_time,
    config?.ui.time_format == "24hour"
      ? t("time.formattedTimestampMonthDayHourMinute.24hour", { ns: "common" })
      : t("time.formattedTimestampMonthDayHourMinute.12hour", { ns: "common" }),
    config?.ui?.timezone,
  );

  return (
    <div
      className="relative size-full cursor-pointer"
      onMouseOver={isMobile ? undefined : () => setIsHovered(true)}
      onMouseLeave={isMobile ? undefined : () => setIsHovered(false)}
      onClick={handleOnClick}
          onAuxClick={(e) => {
        if (e.button === 1) {
          const lane =
            review.severity === "intrusion"
              ? "intrusion"
              : review.severity === "loitering"
                ? "loitering"
                : review.severity === "abandoned"
                  ? "abandoned"
                  : review.severity === "theft"
                    ? "theft"
                    : "review";
          window.open(`${baseUrl}${lane}?id=${review.id}`, "_blank")?.focus();
        }
      }}
      {...swipeHandlers}
    >
      {playingBack && (
        <div className="absolute inset-0 animate-in fade-in">
          <PreviewContent
            review={review}
            relevantPreview={relevantPreview}
            timeRange={timeRange}
            setReviewed={handleSetReviewed}
            setIgnoreClick={setIgnoreClick}
            isPlayingBack={setPlayback}
            onTimeUpdate={onTimeUpdate}
          />
        </div>
      )}
      <ImageLoadingIndicator
        className="absolute inset-0"
        imgLoaded={imgLoaded}
      />
      <div className={`${imgLoaded ? "visible" : "invisible"}`}>
        <img
          ref={imgRef}
          className={`size-full select-none transition-opacity ${
            playingBack ? "opacity-0" : "opacity-100"
          }`}
          style={
            isIOS
              ? {
                  WebkitUserSelect: "none",
                  WebkitTouchCallout: "none",
                }
              : undefined
          }
          draggable={false}
          src={`${apiHost}${review.thumb_path.replace("/media/frigate/", "")}?t=${review.data?.thumb_time ?? review.start_time}`}
          loading={isSafari ? "eager" : "lazy"}
          onLoad={() => {
            onImgLoad();
          }}
          onError={(e) => {
            // Fallback to jpg twin if webp fails to paint
            const img = e.currentTarget;
            if (img.src.includes(".webp")) {
              img.src = img.src.replace(".webp", ".jpg");
            }
          }}
        />
        {!playingBack && review.severity === "loitering" && (
          <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex items-center justify-between bg-amber-500/90 px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-black">
            <span>
              Loitering
              {review.data.metadata?.alert_level
                ? ` · ${review.data.metadata.alert_level}`
                : ""}
            </span>
            <span className="truncate pl-2 normal-case">
              {review.data.zones?.[0] ||
                review.data.metadata?.zone ||
                review.camera}
              {review.data.metadata?.dwell_seconds != null
                ? ` · ${Math.round(review.data.metadata.dwell_seconds)}s`
                : ""}
            </span>
          </div>
        )}
        {!playingBack && review.severity === "intrusion" && (
          <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex items-center justify-between bg-rose-600/90 px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-white">
            <span>Intrusion</span>
            <span className="truncate pl-2 normal-case">
              {review.data.zones?.[0] ||
                review.data.metadata?.zone ||
                review.camera}
            </span>
          </div>
        )}
        {!playingBack && review.severity === "abandoned" && (
          <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex items-center justify-between bg-red-700/90 px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-white">
            <span>Abandoned</span>
            <span className="truncate pl-2 normal-case">
              {review.data.zones?.[0] ||
                review.data.metadata?.zone ||
                review.camera}
              {review.data.metadata?.alone_seconds != null
                ? ` · ${Math.round(review.data.metadata.alone_seconds)}s`
                : ""}
            </span>
          </div>
        )}
        {!playingBack && review.severity === "theft" && (
          <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex items-center justify-between bg-emerald-700/90 px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-white">
            <span>
              Theft
              {review.data.metadata?.alert_level
                ? ` · ${review.data.metadata.alert_level}`
                : ""}
            </span>
            <span className="truncate pl-2 normal-case">
              {review.data.zones?.[0] ||
                review.data.metadata?.zone ||
                review.camera}
              {review.data.metadata?.risk_score != null
                ? ` · Risk: ${Math.round(review.data.metadata.risk_score * 100)}%`
                : ""}
              {review.data.metadata?.sop_id
                ? ` · ${review.data.metadata.sop_id}`
                : ""}
            </span>
          </div>
        )}
        {!playingBack && (
          <div
            className={cn(
              "rounded-t-l pointer-events-none absolute inset-x-0 top-0 h-[30%] w-full bg-gradient-to-b from-black/60 to-transparent",
              !isSafari && "z-10",
              (review.severity === "loitering" ||
                review.severity === "intrusion" ||
                review.severity === "abandoned" ||
                review.severity === "theft") &&
                "opacity-40",
            )}
          />
        )}
        <div
          className={cn(
            "absolute left-0 top-2 flex gap-2",
            !isSafari && "z-40",
          )}
        >
          <Tooltip>
            <div
              className="flex"
              onMouseEnter={() => setTooltipHovering(true)}
              onMouseLeave={() => setTooltipHovering(false)}
            >
              <TooltipTrigger asChild>
                <div className="ml-3 pb-1 text-sm text-white">
                  {(review.severity == "alert" ||
                    review.severity == "detection" ||
                    review.severity == "loitering" ||
                    review.severity == "intrusion" ||
                    review.severity == "abandoned" ||
                    review.severity == "theft") && (
                    <>
                      <Chip
                        className={cn(
                          "flex items-start justify-between space-x-1 z-0 bg-gradient-to-br",
                          playingBack && "hidden",
                          review.has_been_reviewed
                            ? "bg-green-600 from-green-600 to-green-700"
                            : review.severity === "loitering" || review.severity === "theft"
                              ? review.data.metadata?.alert_level === "critical"
                                ? "bg-red-700 from-red-600 to-red-800"
                                : review.data.metadata?.alert_level === "elevated"
                                  ? "bg-amber-600 from-amber-500 to-amber-700"
                                  : "bg-sky-600 from-sky-500 to-sky-700"
                              : review.severity === "intrusion"
                                ? "bg-rose-700 from-rose-600 to-rose-800"
                                : review.severity === "abandoned"
                                  ? "bg-red-700 from-red-600 to-red-800"
                                  : "bg-gray-500 from-gray-400 to-gray-500",
                        )}
                        onClick={() => onClick(review, false, true)}
                      >
                        {review.data.objects.sort().map((object) => {
                          return getIconForLabel(object, "size-3 text-white");
                        })}
                        {review.data.audio.map((audio) => {
                          return getIconForLabel(audio, "size-3 text-white");
                        })}
                      </Chip>
                    </>
                  )}
                </div>
              </TooltipTrigger>
            </div>
            <TooltipContent className="smart-capitalize">
              {review.data.metadata
                ? review.data.metadata.title
                : [
                    ...new Set([
                      ...(review.data.objects || []),
                      ...(review.data.sub_labels || []),
                      ...(review.data.audio || []),
                    ]),
                  ]
                    .filter(
                      (item) =>
                        item !== undefined && !item.includes("-verified"),
                    )
                    .map((text) => getTranslatedLabel(text))
                    .sort()
                    .join(", ")}
            </TooltipContent>
          </Tooltip>
          {!!(
            review.data.metadata?.potential_threat_level &&
            !review.has_been_reviewed
          ) && (
            <Tooltip>
              <div
                className="flex"
                onMouseEnter={() => setTooltipHovering(true)}
                onMouseLeave={() => setTooltipHovering(false)}
              >
                <TooltipTrigger asChild>
                  <div className="pb-1 text-sm text-white">
                    {(review.severity == "alert" ||
                      review.severity == "detection" ||
                      review.severity == "loitering" ||
                      review.severity == "intrusion" ||
                      review.severity == "abandoned" ||
                      review.severity == "theft") && (
                      <>
                        <Chip
                          className={`flex items-start justify-between space-x-1 ${playingBack ? "hidden" : ""} z-0 bg-gray-500 bg-gradient-to-br from-gray-400 to-gray-500`}
                          onClick={() => onClick(review, false, true)}
                        >
                          {review.data.metadata?.potential_threat_level == 1 ? (
                            <MdOutlinePersonSearch className="size-3" />
                          ) : (
                            <FaExclamationTriangle className="size-3" />
                          )}
                        </Chip>
                      </>
                    )}
                  </div>
                </TooltipTrigger>
              </div>
              <TooltipContent className="smart-capitalize">
                {(() => {
                  if (review.severity === "loitering") {
                    const level = review.data.metadata?.alert_level ?? "elevated";
                    const dwell = review.data.metadata?.dwell_seconds;
                    const reasons = review.data.metadata?.reason_codes?.join(", ");
                    const identity = review.data.metadata?.identity;
                    return [
                      `Loitering · ${level}`,
                      identity && identity !== "unknown" ? identity : null,
                      dwell != null ? `${dwell}s dwell` : null,
                      reasons || null,
                    ]
                      .filter(Boolean)
                      .join(" · ");
                  }
                  if (review.severity === "theft") {
                    const level = review.data.metadata?.alert_level ?? "elevated";
                    const asset = review.data.metadata?.asset_label ?? "asset";
                    const reasons = review.data.metadata?.reason_codes?.join(", ");
                    return [
                      `Theft [${level}] · ${asset}`,
                      reasons || null,
                    ]
                      .filter(Boolean)
                      .join(" · ");
                  }
                  const threatLevel =
                    review.data.metadata?.potential_threat_level ?? 0;
                  switch (threatLevel) {
                    case ThreatLevel.NEEDS_REVIEW:
                      return t("needsReview", { ns: "views/events" });
                    case ThreatLevel.SECURITY_CONCERN:
                      return t("securityConcern", { ns: "views/events" });
                    default:
                      return (
                        THREAT_LEVEL_LABELS[threatLevel as ThreatLevel] ||
                        "Unknown"
                      );
                  }
                })()}
              </TooltipContent>
            </Tooltip>
          )}
        </div>
        {!playingBack && (
          <div
            className={cn(
              "rounded-b-l pointer-events-none absolute inset-x-0 bottom-0 h-[20%] w-full bg-gradient-to-t from-black/60 to-transparent",
              !isSafari && "z-10",
            )}
          >
            <div className="mx-3 flex h-full items-end justify-between pb-1 text-sm text-white">
              {review.end_time ? (
                <TimeAgo time={review.start_time * 1000} dense />
              ) : (
                <div>
                  <ActivityIndicator size={24} />
                </div>
              )}
              {formattedDate}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

type PreviewContentProps = {
  review: ReviewSegment;
  relevantPreview: Preview | undefined;
  timeRange: TimeRange;
  setReviewed: () => void;
  setIgnoreClick: (ignore: boolean) => void;
  isPlayingBack: (ended: boolean) => void;
  onTimeUpdate?: (time: number | undefined) => void;
};
function PreviewContent({
  review,
  relevantPreview,
  timeRange,
  setReviewed,
  setIgnoreClick,
  isPlayingBack,
  onTimeUpdate,
}: PreviewContentProps) {
  const apiHost = useApiHost();
  const thumbUrl = `${apiHost}${review.thumb_path.replace("/media/frigate/", "")}?t=${review.data?.thumb_time ?? review.start_time}`;
  const eventId = review.data?.detections?.[0];
  const [previewFailed, setPreviewFailed] = useState(false);

  // Cap hover scrub so stuck-open multi-hour segments don't break the player.
  // Short intrusion segments need a minimum window or VideoPreview is empty.
  const MIN_HOVER =
    review.severity === "intrusion" ||
    review.severity === "loitering" ||
    review.severity === "abandoned" ||
    review.severity === "theft"
      ? 20
      : 0;
  const hoverEnd = Math.min(
    Math.max(
      review.end_time ?? review.start_time + Math.max(MIN_HOVER, 60),
      review.start_time + MIN_HOVER,
    ),
    review.start_time + 120,
  );
  const segmentDuration =
    (review.end_time ?? review.start_time) - review.start_time;
  // Intrusion hover must use the event clip — hourly preview scrub often
  // lands on a black/wrong frame for zone alerts. Loitering keeps prior rule.
  const preferEventClip =
    Boolean(eventId) &&
    (review.severity === "intrusion" ||
      ((review.severity === "loitering" ||
        review.severity === "abandoned" ||
        review.severity === "theft") &&
        segmentDuration < 5));

  if (relevantPreview && !previewFailed && !preferEventClip) {
    return (
      <VideoPreview
        relevantPreview={relevantPreview}
        startTime={review.start_time}
        endTime={hoverEnd}
        setReviewed={setReviewed}
        setIgnoreClick={setIgnoreClick}
        isPlayingBack={isPlayingBack}
        onTimeUpdate={onTimeUpdate}
        windowVisible={true}
        onError={() => setPreviewFailed(true)}
      />
    );
  }

  // Cascade when hourly preview is missing or recordings were rotated:
  // event clip → event preview.gif → in-progress frames → static thumb.
  if (eventId) {
    return (
      <EventClipPreview
        eventId={eventId}
        posterUrl={thumbUrl}
        setReviewed={setReviewed}
        setIgnoreClick={setIgnoreClick}
        isPlayingBack={isPlayingBack}
        onTimeUpdate={onTimeUpdate}
        startTime={review.start_time}
      />
    );
  }

  if (isCurrentHour(review.start_time)) {
    return (
      <InProgressPreview
        camera={review.camera}
        startTime={review.start_time}
        endTime={hoverEnd}
        timeRange={timeRange}
        defaultImageUrl={thumbUrl}
        setReviewed={setReviewed}
        setIgnoreClick={setIgnoreClick}
        isPlayingBack={isPlayingBack}
        onTimeUpdate={onTimeUpdate}
        windowVisible={true}
      />
    );
  }

  return (
    <img className="size-full object-contain bg-black" src={thumbUrl} alt="" />
  );
}

type EventClipPreviewProps = {
  eventId: string;
  posterUrl: string;
  startTime: number;
  setReviewed: () => void;
  setIgnoreClick: (ignore: boolean) => void;
  isPlayingBack: (ended: boolean) => void;
  onTimeUpdate?: (time: number | undefined) => void;
};

function EventClipPreview({
  eventId,
  posterUrl,
  startTime,
  setReviewed,
  setIgnoreClick,
  isPlayingBack,
  onTimeUpdate,
}: EventClipPreviewProps) {
  const apiHost = useApiHost();
  const videoRef = useRef<HTMLVideoElement | null>(null);
  // 0 = try mp4 clip, 1 = try preview.gif, 2 = static poster
  const [mode, setMode] = useState<0 | 1 | 2>(0);

  // Frigate event ids are "{start_ts}-{hash}". Seek clip to the review
  // moment so intrusion hover/detail doesn't start at person first-seen.
  const clipSeekSeconds = useMemo(() => {
    const eventStart = Number(eventId.split("-")[0]);
    if (!Number.isFinite(eventStart) || !startTime) {
      return 0;
    }
    return Math.max(0, startTime - eventStart);
  }, [eventId, startTime]);

  useEffect(() => {
    setIgnoreClick(false);
  }, [setIgnoreClick]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || mode !== 0) {
      return;
    }

    const seekToIntrusion = () => {
      if (!Number.isFinite(video.duration) || video.duration <= 0) {
        video.play().catch(() => {});
        return;
      }
      // Only seek when the intrusion moment exists inside this clip.
      // Otherwise start at 0 (wrong seek → black end-frame).
      if (clipSeekSeconds > 0.25 && clipSeekSeconds < video.duration - 0.5) {
        video.currentTime = clipSeekSeconds;
      } else {
        video.currentTime = 0;
      }
      video.play().catch(() => {});
    };

    const onTime = () => {
      if (onTimeUpdate) {
        onTimeUpdate(startTime + Math.max(0, (video.currentTime || 0) - clipSeekSeconds));
      }
      if (video.duration && video.currentTime / video.duration > 0.5) {
        setReviewed();
      }
    };

    const onEnded = () => {
      setReviewed();
      if (isMobile) {
        isPlayingBack(false);
        if (onTimeUpdate) {
          onTimeUpdate(undefined);
        }
      }
    };

    video.addEventListener("loadedmetadata", seekToIntrusion);
    video.addEventListener("timeupdate", onTime);
    video.addEventListener("ended", onEnded);
    if (video.readyState >= 1) {
      seekToIntrusion();
    }
    return () => {
      video.removeEventListener("loadedmetadata", seekToIntrusion);
      video.removeEventListener("timeupdate", onTime);
      video.removeEventListener("ended", onEnded);
    };
  }, [
    clipSeekSeconds,
    isPlayingBack,
    mode,
    onTimeUpdate,
    setReviewed,
    startTime,
  ]);

  if (mode === 2) {
    return (
      <img className="size-full object-contain bg-black" src={posterUrl} alt="" />
    );
  }

  if (mode === 1) {
    return (
      <img
        className="size-full object-contain bg-black"
        src={`${apiHost}api/events/${eventId}/preview.gif`}
        alt=""
        onLoad={() => setReviewed()}
        onError={() => setMode(2)}
      />
    );
  }

  return (
    <video
      ref={videoRef}
      className="size-full object-contain bg-black"
      src={`${apiHost}api/events/${eventId}/clip.mp4`}
      poster={posterUrl}
      autoPlay
      muted
      playsInline
      preload="auto"
      onError={() => setMode(1)}
      onLoadedData={() => setReviewed()}
    />
  );
}
