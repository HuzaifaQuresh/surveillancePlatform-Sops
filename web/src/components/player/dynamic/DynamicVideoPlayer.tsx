import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApiHost } from "@/api";
import useSWR from "swr";
import { FrigateConfig } from "@/types/frigateConfig";
import { Recording } from "@/types/record";
import { Preview } from "@/types/preview";
import PreviewPlayer, { PreviewController } from "../PreviewPlayer";
import { DynamicVideoController } from "./DynamicVideoController";
import HlsVideoPlayer, { HlsSource } from "../HlsVideoPlayer";
import { useDetailStream } from "@/context/detail-stream-context";
import { TimeRange } from "@/types/timeline";
import ActivityIndicator from "@/components/indicators/activity-indicator";
import { VideoResolutionType } from "@/types/live";
import axios from "axios";
import { cn } from "@/lib/utils";
import { useTranslation } from "react-i18next";
import {
  calculateInpointOffset,
  calculateSeekPosition,
} from "@/utils/videoUtil";
import { isFirefox } from "react-device-detect";

/**
 * Dynamically switches between video playback and scrubbing preview player.
 */
type DynamicVideoPlayerProps = {
  className?: string;
  camera: string;
  timeRange: TimeRange;
  cameraPreviews: Preview[];
  startTimestamp?: number;
  isScrubbing: boolean;
  hotKeys: boolean;
  supportsFullscreen: boolean;
  fullscreen: boolean;
  onControllerReady: (controller: DynamicVideoController) => void;
  onTimestampUpdate?: (timestamp: number) => void;
  onClipEnded?: () => void;
  onSeekToTime?: (timestamp: number, play?: boolean) => void;
  setFullResolution: React.Dispatch<React.SetStateAction<VideoResolutionType>>;
  toggleFullscreen: () => void;
  containerRef?: React.MutableRefObject<HTMLDivElement | null>;
  /** When hour recordings are gone, play the linked object event instead. */
  fallbackEventId?: string;
  fallbackPosterUrl?: string;
  /** Seconds into the event clip where the alert actually starts. */
  fallbackClipSeekSeconds?: number;
};
export default function DynamicVideoPlayer({
  className,
  camera,
  timeRange,
  cameraPreviews,
  startTimestamp,
  isScrubbing,
  hotKeys,
  supportsFullscreen,
  fullscreen,
  onControllerReady,
  onTimestampUpdate,
  onClipEnded,
  onSeekToTime,
  setFullResolution,
  toggleFullscreen,
  containerRef,
  fallbackEventId,
  fallbackPosterUrl,
  fallbackClipSeekSeconds = 0,
}: DynamicVideoPlayerProps) {
  const { t } = useTranslation(["components/player"]);
  const apiHost = useApiHost();
  const { data: config } = useSWR<FrigateConfig>("config");

  // for detail stream context in History
  const {
    isDetailMode,
    camera: contextCamera,
    currentTime,
  } = useDetailStream();

  // controlling playback

  const playerRef = useRef<HTMLVideoElement | null>(null);
  const [previewController, setPreviewController] =
    useState<PreviewController | null>(null);
  const [noRecording, setNoRecording] = useState(false);
  const controller = useMemo(() => {
    if (!config || !playerRef.current || !previewController) {
      return undefined;
    }

    return new DynamicVideoController(
      camera,
      playerRef.current,
      previewController,
      (config.cameras[camera]?.detect?.annotation_offset || 0) / 1000,
      isScrubbing ? "scrubbing" : "playback",
      setNoRecording,
      () => {},
    );
    // we only want to fire once when players are ready
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera, config, playerRef.current, previewController]);

  useEffect(() => {
    if (!controller) {
      return;
    }

    if (controller) {
      onControllerReady(controller);
    }

    // we only want to fire once when players are ready
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [controller]);

  // initial state

  const [isLoading, setIsLoading] = useState(false);
  const [isBuffering, setIsBuffering] = useState(false);
  const [loadingTimeout, setLoadingTimeout] = useState<NodeJS.Timeout>();

  // Don't set source until recordings load - we need accurate startPosition
  // to avoid hls.js clamping to video end when startPosition exceeds duration
  const [source, setSource] = useState<HlsSource | undefined>(undefined);

  // start at correct time

  useEffect(() => {
    if (!isScrubbing) {
      setLoadingTimeout(
        setTimeout(() => {
          // Don't flip back into loading if HLS already resolved.
          setIsLoading(() => !(source || noRecording));
        }, 1000),
      );
    }

    return () => {
      if (loadingTimeout) {
        clearTimeout(loadingTimeout);
      }
    };
    // we only want trigger when scrubbing state changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera, isScrubbing]);

  const onPlayerLoaded = useCallback(() => {
    setIsLoading(false);
    setIsBuffering(false);
    if (loadingTimeout) {
      clearTimeout(loadingTimeout);
    }

    if (!controller || !startTimestamp) {
      return;
    }

    controller.seekToTimestamp(startTimestamp, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startTimestamp, controller]);

  const onTimeUpdate = useCallback(
    (time: number) => {
      if (isScrubbing || !controller || !onTimestampUpdate || time == 0) {
        return;
      }

      if (isLoading) {
        setIsLoading(false);
      }

      if (isBuffering) {
        setIsBuffering(false);
      }

      onTimestampUpdate(controller.getProgress(time));
    },
    [controller, onTimestampUpdate, isBuffering, isLoading, isScrubbing],
  );

  const onUploadFrameToPlus = useCallback(
    (playTime: number) => {
      if (!controller) {
        return;
      }

      const time = controller.getProgress(playTime);
      return axios.post(`/${camera}/plus/${time}`);
    },
    [camera, controller],
  );

  // state of playback player

  const recordingParams = useMemo(
    () => ({
      before: timeRange.before,
      after: timeRange.after,
    }),
    [timeRange],
  );
  const { data: recordings } = useSWR<Recording[]>(
    [`${camera}/recordings`, recordingParams],
    { revalidateOnFocus: false },
  );

  useEffect(() => {
    if (!recordings?.length) {
      if (recordings?.length == 0) {
        setNoRecording(true);
        setIsLoading(false);
        setIsBuffering(false);
        if (loadingTimeout) {
          clearTimeout(loadingTimeout);
        }
      }

      return;
    }

    let startPosition = undefined;

    if (startTimestamp) {
      const inpointOffset = calculateInpointOffset(
        recordingParams.after,
        (recordings || [])[0],
      );

      startPosition = calculateSeekPosition(
        startTimestamp,
        recordings,
        inpointOffset,
      );
    }

    setSource({
      playlist: `${apiHost}vod/${camera}/start/${recordingParams.after}/end/${recordingParams.before}/master.m3u8`,
      startPosition,
    });

    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recordings]);

  useEffect(() => {
    if (!controller || !recordings?.length) {
      return;
    }

    if (playerRef.current) {
      playerRef.current.autoplay = !isScrubbing;
    }

    // Only show loading overlay until HLS resolves — never force it back
    // on after the player has already loaded a source.
    if (!source) {
      setLoadingTimeout(setTimeout(() => setIsLoading(true), 1000));
    }

    controller.newPlayback({
      recordings: recordings ?? [],
      timeRange,
    });

    // we only want this to change when controller or recordings update
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [controller, recordings]);

  useEffect(() => {
    if (!source || noRecording || isScrubbing) {
      return;
    }

    // If HLS never produces frames (rotated/missing segment files), fall back
    // to the linked object event clip / gif so intrusion & loitering still play.
    const timer = setTimeout(() => {
      const video = playerRef.current;
      if (video && video.videoWidth === 0 && video.readyState < 2) {
        setNoRecording(true);
        setIsLoading(false);
        setIsBuffering(false);
      }
    }, 3500);

    return () => clearTimeout(timer);
  }, [source, noRecording, isScrubbing, startTimestamp]);

  const inpointOffset = useMemo(
    () => calculateInpointOffset(recordingParams.after, (recordings || [])[0]),
    [recordingParams, recordings],
  );

  const onValidateClipEnd = useCallback(
    (currentTime: number) => {
      if (!onClipEnded || !controller || !recordings) {
        return;
      }

      if (!isFirefox) {
        onClipEnded();
      }

      // Firefox has a bug where clipEnded can be called prematurely due to buffering
      // we need to validate if the current play-point is truly at the end of available recordings

      const lastRecordingTime = recordings.at(-1)?.start_time;

      if (
        !lastRecordingTime ||
        controller.getProgress(currentTime) < lastRecordingTime
      ) {
        return;
      }

      onClipEnded();
    },
    [onClipEnded, controller, recordings],
  );

  return (
    <>
      {source && (
        <HlsVideoPlayer
          videoRef={playerRef}
          containerRef={containerRef}
          visible={!(isScrubbing || (isLoading && !source))}
          currentSource={source}
          hotKeys={hotKeys}
          supportsFullscreen={supportsFullscreen}
          fullscreen={fullscreen}
          inpointOffset={inpointOffset}
          onTimeUpdate={onTimeUpdate}
          onPlayerLoaded={onPlayerLoaded}
          onClipEnded={onValidateClipEnd}
          onSeekToTime={(timestamp, play) => {
            if (onSeekToTime) {
              onSeekToTime(timestamp, play);
            }
          }}
          onPlaying={() => {
            if (isScrubbing) {
              playerRef.current?.pause();
            }

            if (loadingTimeout) {
              clearTimeout(loadingTimeout);
            }

            setNoRecording(false);
          }}
          setFullResolution={setFullResolution}
          onUploadFrame={onUploadFrameToPlus}
          toggleFullscreen={toggleFullscreen}
          onError={(error) => {
            if (error == "stalled" && !isScrubbing) {
              setIsBuffering(true);
            } else if (error == "startup") {
              // HLS failed to start → event clip / gif fallback
              setNoRecording(true);
              setIsLoading(false);
              setIsBuffering(false);
            }
          }}
          isDetailMode={isDetailMode}
          camera={contextCamera || camera}
          currentTimeOverride={currentTime}
        />
      )}
      <PreviewPlayer
        className={cn(
          className,
          // Scrub preview only while scrubbing, or while waiting for HLS.
          // Never cover an already-loaded source with "No Preview Found".
          (isScrubbing || (isLoading && !source)) && !noRecording
            ? "visible"
            : "hidden",
        )}
        camera={camera}
        timeRange={timeRange}
        cameraPreviews={cameraPreviews}
        startTime={startTimestamp}
        isScrubbing={isScrubbing}
        onControllerReady={(previewController) =>
          setPreviewController(previewController)
        }
      />
      {!isScrubbing && (isLoading || isBuffering) && !noRecording && !source && (
        <ActivityIndicator className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2" />
      )}
      {!isScrubbing && noRecording && (
        <EventRecordingFallback
          apiHost={apiHost}
          eventId={fallbackEventId}
          posterUrl={fallbackPosterUrl}
          emptyLabel={t("noRecordingsFoundForThisTime")}
          clipSeekSeconds={fallbackClipSeekSeconds}
        />
      )}
    </>
  );
}

function EventRecordingFallback({
  apiHost,
  eventId,
  posterUrl,
  emptyLabel,
  clipSeekSeconds = 0,
}: {
  apiHost: string;
  eventId?: string;
  posterUrl?: string;
  emptyLabel: string;
  clipSeekSeconds?: number;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [mode, setMode] = useState<"clip" | "gif" | "empty">(
    eventId ? "clip" : "empty",
  );

  useEffect(() => {
    setMode(eventId ? "clip" : "empty");
  }, [eventId]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || mode !== "clip") {
      return;
    }

    const seekToAlert = () => {
      if (!Number.isFinite(video.duration) || video.duration <= 0) {
        video.play().catch(() => {});
        return;
      }
      if (clipSeekSeconds > 0.25 && clipSeekSeconds < video.duration - 0.5) {
        video.currentTime = clipSeekSeconds;
      } else {
        video.currentTime = 0;
      }
      video.play().catch(() => {});
    };

    video.addEventListener("loadedmetadata", seekToAlert);
    if (video.readyState >= 1) {
      seekToAlert();
    }
    return () => video.removeEventListener("loadedmetadata", seekToAlert);
  }, [clipSeekSeconds, mode, eventId]);

  if (!eventId || mode === "empty") {
    return (
      <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-black/80 p-4 text-center">
        {posterUrl ? (
          <img
            src={posterUrl}
            alt=""
            className="max-h-[70%] max-w-full object-contain"
          />
        ) : null}
        <div className="text-sm text-white/90">{emptyLabel}</div>
      </div>
    );
  }

  if (mode === "gif") {
    return (
      <div className="absolute inset-0 flex items-center justify-center bg-black">
        <img
          className="max-h-full max-w-full object-contain"
          src={`${apiHost}api/events/${eventId}/preview.gif`}
          alt=""
          onError={() => setMode("empty")}
        />
      </div>
    );
  }

  return (
    <div className="absolute inset-0 flex items-center justify-center bg-black">
      <video
        ref={videoRef}
        className="max-h-full max-w-full object-contain"
        src={`${apiHost}api/events/${eventId}/clip.mp4`}
        poster={posterUrl}
        controls
        autoPlay
        muted
        playsInline
        onError={() => setMode("gif")}
      />
    </div>
  );
}
