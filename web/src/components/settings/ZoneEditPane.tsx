import Heading from "../ui/heading";
import { Separator } from "../ui/separator";
import { Button } from "@/components/ui/button";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { useCallback, useEffect, useMemo, useState } from "react";
import { FrigateConfig } from "@/types/frigateConfig";
import useSWR from "swr";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { ZoneFormValuesType, Polygon } from "@/types/canvas";
import { reviewQueries } from "@/utils/zoneEdutUtil";
import { Switch } from "../ui/switch";
import { Label } from "../ui/label";
import PolygonEditControls from "./PolygonEditControls";
import { FaCheckCircle } from "react-icons/fa";
import axios from "axios";
import { Toaster } from "@/components/ui/sonner";
import { toast } from "sonner";
import { flattenPoints, interpolatePoints } from "@/utils/canvasUtil";
import ActivityIndicator from "../indicators/activity-indicator";
import { getAttributeLabels } from "@/utils/iconUtil";
import { Trans, useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { LuExternalLink } from "react-icons/lu";
import { useDocDomain } from "@/hooks/use-doc-domain";
import { getTranslatedLabel } from "@/utils/i18n";
import NameAndIdFields from "../input/NameAndIdFields";

type ZoneEditPaneProps = {
  polygons?: Polygon[];
  setPolygons: React.Dispatch<React.SetStateAction<Polygon[]>>;
  activePolygonIndex?: number;
  scaledWidth?: number;
  scaledHeight?: number;
  isLoading: boolean;
  setIsLoading: React.Dispatch<React.SetStateAction<boolean>>;
  onSave?: () => void;
  onCancel?: () => void;
  setActiveLine: React.Dispatch<React.SetStateAction<number | undefined>>;
  snapPoints: boolean;
  setSnapPoints: React.Dispatch<React.SetStateAction<boolean>>;
};

export default function ZoneEditPane({
  polygons,
  setPolygons,
  activePolygonIndex,
  scaledWidth,
  scaledHeight,
  isLoading,
  setIsLoading,
  onSave,
  onCancel,
  setActiveLine,
  snapPoints,
  setSnapPoints,
}: ZoneEditPaneProps) {
  const { t } = useTranslation(["views/settings"]);
  const { getLocaleDocUrl } = useDocDomain();
  const { data: config, mutate: updateConfig } =
    useSWR<FrigateConfig>("config");

  const cameras = useMemo(() => {
    if (!config) {
      return [];
    }

    return Object.values(config.cameras)
      .filter((conf) => conf.ui.dashboard && conf.enabled_in_config)
      .sort((aConf, bConf) => aConf.ui.order - bConf.ui.order);
  }, [config]);

  const polygon = useMemo(() => {
    if (polygons && activePolygonIndex !== undefined) {
      return polygons[activePolygonIndex];
    } else {
      return null;
    }
  }, [polygons, activePolygonIndex]);

  const cameraConfig = useMemo(() => {
    if (polygon?.camera && config) {
      return config.cameras[polygon.camera];
    }
  }, [polygon, config]);

  const [lineA, lineB, lineC, lineD] = useMemo(() => {
    const distances =
      polygon?.camera &&
      polygon?.name &&
      config?.cameras[polygon.camera]?.zones[polygon.name]?.distances;

    return Array.isArray(distances)
      ? distances.map((value) => parseFloat(value) || 0)
      : [undefined, undefined, undefined, undefined];
  }, [polygon, config]);

  const formSchema = z
    .object({
      name: z
        .string()
        .min(2, {
          message: t(
            "masksAndZones.form.zoneName.error.mustBeAtLeastTwoCharacters",
          ),
        })
        .transform((val: string) => val.trim().replace(/\s+/g, "_"))
        .refine(
          (value: string) => {
            return !cameras.map((cam) => cam.name).includes(value);
          },
          {
            message: t(
              "masksAndZones.form.zoneName.error.mustNotBeSameWithCamera",
            ),
          },
        )
        .refine(
          (value: string) => {
            const otherPolygonNames =
              polygons
                ?.filter((_, index) => index !== activePolygonIndex)
                .map((polygon) => polygon.name) || [];

            return !otherPolygonNames.includes(value);
          },
          {
            message: t("masksAndZones.form.zoneName.error.alreadyExists"),
          },
        )
        .refine(
          (value: string) => {
            return !value.includes(".");
          },
          {
            message: t(
              "masksAndZones.form.zoneName.error.mustNotContainPeriod",
            ),
          },
        ),
      friendly_name: z
        .string()
        .min(2, {
          message: t(
            "masksAndZones.form.zoneName.error.mustBeAtLeastTwoCharacters",
          ),
        })
        .refine(
          (value: string) => {
            return !cameras.map((cam) => cam.name).includes(value);
          },
          {
            message: t(
              "masksAndZones.form.zoneName.error.mustNotBeSameWithCamera",
            ),
          },
        )
        .refine(
          (value: string) => {
            const otherPolygonNames =
              polygons
                ?.filter((_, index) => index !== activePolygonIndex)
                .map((polygon) => polygon.name) || [];

            return !otherPolygonNames.includes(value);
          },
          {
            message: t("masksAndZones.form.zoneName.error.alreadyExists"),
          },
        ),
      inertia: z.coerce
        .number()
        .min(1, {
          message: t("masksAndZones.form.inertia.error.mustBeAboveZero"),
        })
        .or(z.literal("")),
      loitering_time: z.coerce
        .number()
        .min(0, {
          message: t(
            "masksAndZones.form.loiteringTime.error.mustBeGreaterOrEqualZero",
          ),
        })
        .optional()
        .or(z.literal("")),
      isFinished: z.boolean().refine(() => polygon?.isFinished === true, {
        message: t("masksAndZones.form.polygonDrawing.error.mustBeFinished"),
      }),
      objects: z.array(z.string()).optional(),
      intrusion_enabled: z.boolean().default(false),
      intrusion_objects: z.array(z.string()).optional(),
      loitering_enabled: z.boolean().default(false),
      loitering_objects: z.array(z.string()).optional(),
      abandoned_enabled: z.boolean().default(false),
      abandoned_unattended_time: z.coerce
        .number()
        .min(0.5)
        .optional()
        .or(z.literal("")),
      abandoned_distance_threshold: z.coerce
        .number()
        .min(10)
        .optional()
        .or(z.literal("")),
      abandoned_cooldown_seconds: z.coerce
        .number()
        .min(0)
        .optional()
        .or(z.literal("")),
      theft_enabled: z.boolean().default(false),
      theft_assets: z.array(z.string()).optional(),
      association_inertia: z.coerce.number().min(1).optional().or(z.literal("")),
      association_distance_ratio: z.coerce.number().min(0.02).max(1.0).optional().or(z.literal("")),
      carry_confirm_seconds: z.coerce.number().min(0).optional().or(z.literal("")),
      missing_verify_seconds: z.coerce.number().min(0).optional().or(z.literal("")),
      theft_cooldown_seconds: z.coerce.number().min(0).optional().or(z.literal("")),
      theft_min_score: z.coerce.number().min(0).max(1).optional().or(z.literal("")),
      theft_zone_weight: z.coerce.number().min(0).max(1).optional().or(z.literal("")),
      theft_min_risk_score: z.coerce.number().min(0).max(1).optional().or(z.literal("")),
      theft_after_hours_boost: z.boolean().default(true),
      theft_business_hours_start: z.coerce.number().min(0).max(23).optional().or(z.literal("")),
      theft_business_hours_end: z.coerce.number().min(0).max(23).optional().or(z.literal("")),
      exit_zones: z.string().optional().or(z.literal("")),
      suppress_zones: z.string().optional().or(z.literal("")),
      grace_seconds: z.coerce
        .number()
        .min(0)
        .optional()
        .or(z.literal("")),
      cooldown_seconds: z.coerce
        .number()
        .min(0)
        .optional()
        .or(z.literal("")),
      min_score: z.coerce
        .number()
        .min(0)
        .max(1)
        .optional()
        .or(z.literal("")),
      zone_weight: z.coerce
        .number()
        .min(0)
        .max(1)
        .optional()
        .or(z.literal("")),
      after_hours_boost: z.boolean().default(true),
      business_hours_start: z.coerce
        .number()
        .min(0)
        .max(23)
        .optional()
        .or(z.literal("")),
      business_hours_end: z.coerce
        .number()
        .min(0)
        .max(23)
        .optional()
        .or(z.literal("")),
      identity_enabled: z.boolean().default(false),
      allow_identities: z.string().optional().or(z.literal("")),
      deny_identities: z.string().optional().or(z.literal("")),
      allow_mode: z.enum(["suppress", "downgrade"]).default("suppress"),
      unknown_boost: z.boolean().default(false),
      adaptive_enabled: z.boolean().default(false),
      adaptive_busy_threshold: z.coerce
        .number()
        .min(1)
        .optional()
        .or(z.literal("")),
      adaptive_suppress_info_when_busy: z.boolean().default(true),
      adaptive_cooldown_scale: z.coerce
        .number()
        .min(1)
        .max(5)
        .optional()
        .or(z.literal("")),
      review_alerts: z.boolean().default(false).optional(),
      review_detections: z.boolean().default(false).optional(),
      speedEstimation: z.boolean().default(false),
      lineA: z.coerce
        .number()
        .min(0.1, {
          message: t("masksAndZones.form.distance.error.text"),
        })
        .optional()
        .or(z.literal("")),
      lineB: z.coerce
        .number()
        .min(0.1, {
          message: t("masksAndZones.form.distance.error.text"),
        })
        .optional()
        .or(z.literal("")),
      lineC: z.coerce
        .number()
        .min(0.1, {
          message: t("masksAndZones.form.distance.error.text"),
        })
        .optional()
        .or(z.literal("")),
      lineD: z.coerce
        .number()
        .min(0.1, {
          message: t("masksAndZones.form.distance.error.text"),
        })
        .optional()
        .or(z.literal("")),
      speed_threshold: z.coerce
        .number()
        .min(0.1, {
          message: t(
            "masksAndZones.form.speedThreshold.error.mustBeGreaterOrEqualZero",
          ),
        })
        .optional()
        .or(z.literal("")),
    })
    .refine(
      (data) => {
        if (data.speedEstimation) {
          return !!data.lineA && !!data.lineB && !!data.lineC && !!data.lineD;
        }
        return true;
      },
      {
        message: t("masksAndZones.form.distance.error.mustBeFilled"),
        path: ["speedEstimation"],
      },
    )
    .refine(
      (data) => {
        // Prevent speed estimation when loitering_time is greater than 0
        return !(
          data.speedEstimation &&
          data.loitering_time &&
          data.loitering_time > 0
        );
      },
      {
        message: t(
          "masksAndZones.zones.speedThreshold.toast.error.loiteringTimeError",
        ),
        path: ["loitering_time"],
      },
    );

  const form = useForm<z.infer<typeof formSchema>>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    defaultValues: {
      name: polygon?.name ?? "",
      friendly_name: polygon?.friendly_name ?? polygon?.name ?? "",
      intrusion_enabled:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.intrusion?.enabled ??
             (config?.cameras[polygon.camera]?.zones[polygon.name]?.inertia !== undefined))
          : false,
      loitering_enabled:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.enabled ??
             (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering_time !== undefined &&
              config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering_time > 0))
          : false,
      abandoned_enabled:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.abandoned?.enabled ?? false)
          : false,
      abandoned_unattended_time:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.abandoned?.unattended_time ?? 5)
          : 5,
      abandoned_distance_threshold:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.abandoned?.distance_threshold ?? 100)
          : 100,
      abandoned_cooldown_seconds:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.abandoned?.cooldown_seconds ?? 120)
          : 120,
      inertia:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.intrusion?.inertia ??
             config?.cameras[polygon.camera]?.zones[polygon.name]?.inertia ?? 3)
          : 3,
      loitering_time:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.loitering_time ??
             config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering_time ?? 15)
          : 15,
      grace_seconds:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.grace_seconds ?? 5)
          : 5,
      cooldown_seconds:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.cooldown_seconds ?? 120)
          : 120,
      min_score:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.min_score ?? 0.5)
          : 0.5,
      zone_weight:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.zone_weight ?? 0.25)
          : 0.25,
      after_hours_boost:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.after_hours_boost ?? true)
          : true,
      business_hours_start:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.business_hours_start ?? 8)
          : 8,
      business_hours_end:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.business_hours_end ?? 18)
          : 18,
      identity_enabled:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.identity_enabled ?? false)
          : false,
      allow_identities:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.allow_identities ?? []).join(", ")
          : "",
      deny_identities:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.deny_identities ?? []).join(", ")
          : "",
      allow_mode:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.allow_mode ?? "suppress")
          : "suppress",
      unknown_boost:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.unknown_boost ?? false)
          : false,
      adaptive_enabled:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.adaptive_enabled ?? false)
          : false,
      adaptive_busy_threshold:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.adaptive_busy_threshold ?? 5)
          : 5,
      adaptive_suppress_info_when_busy:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.adaptive_suppress_info_when_busy ?? true)
          : true,
      adaptive_cooldown_scale:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.adaptive_cooldown_scale ?? 1.5)
          : 1.5,
      isFinished: polygon?.isFinished ?? false,
      objects: polygon?.objects ?? [],
      intrusion_objects:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.intrusion?.objects ??
             config?.cameras[polygon.camera]?.zones[polygon.name]?.objects ?? [])
          : [],
      loitering_objects:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.loitering?.objects ??
             config?.cameras[polygon.camera]?.zones[polygon.name]?.objects ?? [])
          : [],
      theft_enabled:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.enabled ?? false)
          : false,
      theft_assets:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.assets ?? [
              "backpack",
              "handbag",
              "suitcase",
              "laptop",
              "cell phone",
              "briefcase",
            ])
          : [
              "backpack",
              "handbag",
              "suitcase",
              "laptop",
              "cell phone",
              "briefcase",
            ],
      association_inertia:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.association_inertia ?? 5)
          : 5,
      association_distance_ratio:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.association_distance_ratio ?? 0.18)
          : 0.18,
      carry_confirm_seconds:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.carry_confirm_seconds ?? 2.0)
          : 2.0,
      missing_verify_seconds:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.missing_verify_seconds ?? 5.0)
          : 5.0,
      theft_cooldown_seconds:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.cooldown_seconds ?? 120)
          : 120,
      theft_min_score:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.min_score ?? 0.5)
          : 0.5,
      theft_zone_weight:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.zone_weight ?? 0.4)
          : 0.4,
      theft_min_risk_score:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.min_risk_score ?? 0.55)
          : 0.55,
      theft_after_hours_boost:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.after_hours_boost ?? true)
          : true,
      theft_business_hours_start:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.business_hours_start ?? 8)
          : 8,
      theft_business_hours_end:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.business_hours_end ?? 18)
          : 18,
      exit_zones:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.exit_zones ?? []).join(", ")
          : "",
      suppress_zones:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.theft?.suppress_zones ?? []).join(", ")
          : "",
      speedEstimation: !!(lineA || lineB || lineC || lineD),
      lineA,
      lineB,
      lineC,
      lineD,
      speed_threshold:
        (polygon?.camera && polygon?.name)
          ? (config?.cameras[polygon.camera]?.zones[polygon.name]?.intrusion?.speed_threshold ??
             config?.cameras[polygon.camera]?.zones[polygon.name]?.speed_threshold)
          : undefined,
    },
  });

  useEffect(() => {
    if (
      form.watch("speedEstimation") &&
      polygon &&
      polygon.points.length !== 4
    ) {
      toast.error(
        t("masksAndZones.zones.speedThreshold.toast.error.pointLengthError"),
      );
      form.setValue("speedEstimation", false);
    }
  }, [polygon, form, t]);

  const saveToConfig = useCallback(
    async (
      values: any, // values submitted via the form
      _objects: string[],
    ) => {
      const {
        name: zoneName,
        friendly_name,
        intrusion_enabled,
        loitering_enabled,
        abandoned_enabled,
        abandoned_unattended_time,
        abandoned_distance_threshold,
        abandoned_cooldown_seconds,
        inertia,
        loitering_time,
        grace_seconds,
        cooldown_seconds,
        min_score,
        zone_weight,
        after_hours_boost,
        business_hours_start,
        business_hours_end,
        identity_enabled,
        allow_identities,
        deny_identities,
        allow_mode,
        unknown_boost,
        adaptive_enabled,
        adaptive_busy_threshold,
        adaptive_suppress_info_when_busy,
        adaptive_cooldown_scale,
        intrusion_objects = [],
        loitering_objects = [],
        theft_enabled,
        theft_assets = [],
        association_inertia,
        association_distance_ratio,
        carry_confirm_seconds,
        missing_verify_seconds,
        theft_cooldown_seconds,
        theft_min_score,
        theft_zone_weight,
        theft_min_risk_score,
        theft_after_hours_boost,
        theft_business_hours_start,
        theft_business_hours_end,
        exit_zones,
        suppress_zones,
        speedEstimation,
        lineA,
        lineB,
        lineC,
        lineD,
        speed_threshold,
      } = values;
      const parseCsv = (raw: string | undefined) =>
        (raw || "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);

      if (!scaledWidth || !scaledHeight || !polygon) {
        return;
      }
      let mutatedConfig = config;
      let alertQueries = "";
      let detectionQueries = "";

      const renamingZone = zoneName != polygon.name && polygon.name != "";

      if (renamingZone) {
        // rename - delete old zone and replace with new
        const zoneInAlerts =
          cameraConfig?.review.alerts.required_zones.includes(polygon.name) ??
          false;
        const zoneInDetections =
          cameraConfig?.review.detections.required_zones.includes(
            polygon.name,
          ) ?? false;

        const {
          alertQueries: renameAlertQueries,
          detectionQueries: renameDetectionQueries,
        } = reviewQueries(
          polygon.name,
          false,
          false,
          polygon.camera,
          cameraConfig?.review.alerts.required_zones || [],
          cameraConfig?.review.detections.required_zones || [],
        );

        try {
          await axios.put(
            `config/set?cameras.${polygon.camera}.zones.${polygon.name}${renameAlertQueries}${renameDetectionQueries}`,
            {
              requires_restart: 0,
              update_topic: `config/cameras/${polygon.camera}/zones`,
            },
          );

          // Wait for the config to be updated
          mutatedConfig = await updateConfig();
        } catch (error) {
          toast.error(t("toast.save.error.noMessage", { ns: "common" }), {
            position: "top-center",
          });
          return;
        }

        // make sure new zone name is readded to review
        ({ alertQueries, detectionQueries } = reviewQueries(
          zoneName,
          zoneInAlerts,
          zoneInDetections,
          polygon.camera,
          mutatedConfig?.cameras[polygon.camera]?.review.alerts
            .required_zones || [],
          mutatedConfig?.cameras[polygon.camera]?.review.detections
            .required_zones || [],
        ));
      }

      const coordinates = flattenPoints(
        interpolatePoints(polygon.points, scaledWidth, scaledHeight, 1, 1),
      ).join(",");

      const intObjects = intrusion_objects || [];
      let intrusionObjectsQuery = intObjects.map((obj: string) =>
        `&cameras.${polygon?.camera}.zones.${zoneName}.intrusion.objects=${obj}`
      ).join("");
      if (intObjects.length === 0) {
        intrusionObjectsQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.intrusion.objects`;
      }

      const loitObjects = loitering_objects || [];
      let loiteringObjectsQuery = loitObjects.map((obj: string) =>
        `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.objects=${obj}`
      ).join("");
      if (loitObjects.length === 0) {
        loiteringObjectsQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.objects`;
      }

      const theftObjectsQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.theft.objects=person`;

      const theftAssets = theft_assets || [];
      let theftAssetsQuery = theftAssets.map((obj: string) =>
        `&cameras.${polygon?.camera}.zones.${zoneName}.theft.assets=${obj}`
      ).join("");
      if (theftAssets.length === 0) {
        theftAssetsQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.theft.assets`;
      }

      const unionObjects = Array.from(new Set([...intObjects, ...loitObjects, "person", ...theftAssets]));
      let rootObjectsQuery = unionObjects.map((obj: string) =>
        `&cameras.${polygon?.camera}.zones.${zoneName}.objects=${obj}`
      ).join("");
      if (unionObjects.length === 0) {
        rootObjectsQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.objects`;
      }

      const theftEnabledQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.theft.enabled=${theft_enabled ? "True" : "False"}`;
      const assocInertiaQuery = association_inertia !== "" && association_inertia !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.association_inertia=${association_inertia}` : "";
      const assocDistQuery = association_distance_ratio !== "" && association_distance_ratio !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.association_distance_ratio=${association_distance_ratio}` : "";
      const carryConfirmQuery = carry_confirm_seconds !== "" && carry_confirm_seconds !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.carry_confirm_seconds=${carry_confirm_seconds}` : "";
      const missingVerifyQuery = missing_verify_seconds !== "" && missing_verify_seconds !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.missing_verify_seconds=${missing_verify_seconds}` : "";
      const theftCooldownQuery = theft_cooldown_seconds !== "" && theft_cooldown_seconds !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.cooldown_seconds=${theft_cooldown_seconds}` : "";
      const theftMinScoreQuery = theft_min_score !== "" && theft_min_score !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.min_score=${theft_min_score}` : "";
      const theftWeightQuery = theft_zone_weight !== "" && theft_zone_weight !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.zone_weight=${theft_zone_weight}` : "";
      const theftMinRiskQuery = theft_min_risk_score !== "" && theft_min_risk_score !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.min_risk_score=${theft_min_risk_score}` : "";
      const theftAfterHoursQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.theft.after_hours_boost=${theft_after_hours_boost ? "True" : "False"}`;
      const theftBizStartQuery = theft_business_hours_start !== "" && theft_business_hours_start !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.business_hours_start=${theft_business_hours_start}` : "";
      const theftBizEndQuery = theft_business_hours_end !== "" && theft_business_hours_end !== undefined ? `&cameras.${polygon?.camera}.zones.${zoneName}.theft.business_hours_end=${theft_business_hours_end}` : "";

      const exitZoneList = parseCsv(exit_zones);
      let exitZonesQuery = exitZoneList.map((zName: string) =>
        `&cameras.${polygon?.camera}.zones.${zoneName}.theft.exit_zones=${encodeURIComponent(zName)}`
      ).join("");
      if (exitZoneList.length === 0) {
        exitZonesQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.theft.exit_zones`;
      }

      const suppressZoneList = parseCsv(suppress_zones);
      let suppressZonesQuery = suppressZoneList.map((zName: string) =>
        `&cameras.${polygon?.camera}.zones.${zoneName}.theft.suppress_zones=${encodeURIComponent(zName)}`
      ).join("");
      if (suppressZoneList.length === 0) {
        suppressZonesQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.theft.suppress_zones`;
      }

      const intrusionEnabledQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.intrusion.enabled=${intrusion_enabled ? "True" : "False"}`;
      const intrusionInertiaQuery = inertia ? `&cameras.${polygon?.camera}.zones.${zoneName}.intrusion.inertia=${inertia}` : "";
      
      const loiteringEnabledQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.enabled=${loitering_enabled ? "True" : "False"}`;
      const loiteringTimeQuery = loitering_time >= 0 ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.loitering_time=${loitering_time}` : "";
      const abandonedEnabledQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.abandoned.enabled=${abandoned_enabled ? "True" : "False"}`;
      const abandonedTimeQuery =
        abandoned_unattended_time !== "" && abandoned_unattended_time !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.abandoned.unattended_time=${abandoned_unattended_time}`
          : "";
      const abandonedDistanceQuery =
        abandoned_distance_threshold !== "" &&
        abandoned_distance_threshold !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.abandoned.distance_threshold=${abandoned_distance_threshold}`
          : "";
      const abandonedCooldownQuery =
        abandoned_cooldown_seconds !== "" &&
        abandoned_cooldown_seconds !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.abandoned.cooldown_seconds=${abandoned_cooldown_seconds}`
          : "";
      const graceQuery =
        grace_seconds !== "" && grace_seconds !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.grace_seconds=${grace_seconds}`
          : "";
      const cooldownQuery =
        cooldown_seconds !== "" && cooldown_seconds !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.cooldown_seconds=${cooldown_seconds}`
          : "";
      const minScoreQuery =
        min_score !== "" && min_score !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.min_score=${min_score}`
          : "";
      const zoneWeightQuery =
        zone_weight !== "" && zone_weight !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.zone_weight=${zone_weight}`
          : "";
      const afterHoursQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.after_hours_boost=${after_hours_boost ? "True" : "False"}`;
      const bizStartQuery =
        business_hours_start !== "" && business_hours_start !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.business_hours_start=${business_hours_start}`
          : "";
      const bizEndQuery =
        business_hours_end !== "" && business_hours_end !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.business_hours_end=${business_hours_end}`
          : "";
      const identityEnabledQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.identity_enabled=${identity_enabled ? "True" : "False"}`;
      const allowList = parseCsv(allow_identities);
      let allowIdentitiesQuery = allowList
        .map(
          (name: string) =>
            `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.allow_identities=${encodeURIComponent(name)}`,
        )
        .join("");
      if (allowList.length === 0) {
        allowIdentitiesQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.allow_identities`;
      }
      const denyList = parseCsv(deny_identities);
      let denyIdentitiesQuery = denyList
        .map(
          (name: string) =>
            `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.deny_identities=${encodeURIComponent(name)}`,
        )
        .join("");
      if (denyList.length === 0) {
        denyIdentitiesQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.deny_identities`;
      }
      const allowModeQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.allow_mode=${allow_mode || "suppress"}`;
      const unknownBoostQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.unknown_boost=${unknown_boost ? "True" : "False"}`;
      const adaptiveEnabledQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.adaptive_enabled=${adaptive_enabled ? "True" : "False"}`;
      const adaptiveBusyQuery =
        adaptive_busy_threshold !== "" && adaptive_busy_threshold !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.adaptive_busy_threshold=${adaptive_busy_threshold}`
          : "";
      const adaptiveSuppressQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.adaptive_suppress_info_when_busy=${adaptive_suppress_info_when_busy ? "True" : "False"}`;
      const adaptiveCooldownQuery =
        adaptive_cooldown_scale !== "" && adaptive_cooldown_scale !== undefined
          ? `&cameras.${polygon?.camera}.zones.${zoneName}.loitering.adaptive_cooldown_scale=${adaptive_cooldown_scale}`
          : "";

      let distancesQuery = "";
      const distances = [lineA, lineB, lineC, lineD].filter(Boolean).join(",");
      if (speedEstimation) {
        distancesQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.distances=${distances}`;
      } else {
        if (distances != "") {
          distancesQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.distances`;
        }
      }

      let speedThresholdQuery = "";
      if (speed_threshold >= 0 && speedEstimation) {
        speedThresholdQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.intrusion.speed_threshold=${speed_threshold}`;
      } else {
        if (
          polygon?.camera &&
          polygon?.name &&
          (config?.cameras[polygon.camera]?.zones[polygon.name]?.intrusion?.speed_threshold ||
           config?.cameras[polygon.camera]?.zones[polygon.name]?.speed_threshold)
        ) {
          speedThresholdQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.intrusion.speed_threshold`;
        }
      }

      let friendlyNameQuery = "";
      if (friendly_name && friendly_name !== zoneName) {
        friendlyNameQuery = `&cameras.${polygon?.camera}.zones.${zoneName}.friendly_name=${encodeURIComponent(friendly_name)}`;
      }

      axios
        .put(
          `config/set?cameras.${polygon?.camera}.zones.${zoneName}.coordinates=${coordinates}${intrusionEnabledQuery}${intrusionInertiaQuery}${loiteringEnabledQuery}${loiteringTimeQuery}${graceQuery}${cooldownQuery}${minScoreQuery}${zoneWeightQuery}${afterHoursQuery}${bizStartQuery}${bizEndQuery}${identityEnabledQuery}${allowIdentitiesQuery}${denyIdentitiesQuery}${allowModeQuery}${unknownBoostQuery}${adaptiveEnabledQuery}${adaptiveBusyQuery}${adaptiveSuppressQuery}${adaptiveCooldownQuery}${abandonedEnabledQuery}${abandonedTimeQuery}${abandonedDistanceQuery}${abandonedCooldownQuery}${theftEnabledQuery}${theftObjectsQuery}${theftAssetsQuery}${assocInertiaQuery}${assocDistQuery}${carryConfirmQuery}${missingVerifyQuery}${theftCooldownQuery}${theftMinScoreQuery}${theftWeightQuery}${theftMinRiskQuery}${theftAfterHoursQuery}${theftBizStartQuery}${theftBizEndQuery}${exitZonesQuery}${suppressZonesQuery}${speedThresholdQuery}${distancesQuery}${rootObjectsQuery}${intrusionObjectsQuery}${loiteringObjectsQuery}${friendlyNameQuery}${alertQueries}${detectionQueries}`,
          {
            requires_restart: 0,
            update_topic: `config/cameras/${polygon.camera}/zones`,
          },
        )
        .then((res) => {
          if (res.status === 200) {
            toast.success(
              t("masksAndZones.zones.toast.success", {
                zoneName: friendly_name || zoneName,
              }),
              {
                position: "top-center",
              },
            );
            updateConfig();
          } else {
            toast.error(
              t("toast.save.error.title", {
                errorMessage: res.statusText,
                ns: "common",
              }),
              {
                position: "top-center",
              },
            );
          }
        })
        .catch((error) => {
          const errorMessage =
            error.response?.data?.message ||
            error.response?.data?.detail ||
            "Unknown error";
          toast.error(
            t("toast.save.error.title", {
              errorMessage,
              ns: "common",
            }),
            {
              position: "top-center",
            },
          );
        })
        .finally(() => {
          setIsLoading(false);
        });
    },
    [
      config,
      updateConfig,
      polygon,
      scaledWidth,
      scaledHeight,
      setIsLoading,
      cameraConfig,
      t,
    ],
  );

  function onSubmit(values: z.infer<typeof formSchema>) {
    if (activePolygonIndex === undefined || !values || !polygons) {
      return;
    }
    setIsLoading(true);

    saveToConfig(
      values as ZoneFormValuesType,
      polygons[activePolygonIndex].objects,
    );

    if (onSave) {
      onSave();
    }
  }

  useEffect(() => {
    document.title = t("masksAndZones.zones.documentTitle");
  }, [t]);

  if (!polygon) {
    return;
  }

  return (
    <>
      <Toaster position="top-center" closeButton={true} />
      <Heading as="h3" className="my-2">
        {polygon.name.length
          ? t("masksAndZones.zones.edit")
          : t("masksAndZones.zones.add")}
      </Heading>
      <div className="my-2 text-sm text-muted-foreground">
        <p>{t("masksAndZones.zones.desc.title")}</p>
      </div>
      <Separator className="my-3 bg-secondary" />
      {polygons && activePolygonIndex !== undefined && (
        <div className="my-2 flex w-full flex-row justify-between text-sm">
          <div className="my-1 inline-flex">
            {t("masksAndZones.zones.point", {
              count: polygons[activePolygonIndex].points.length,
            })}

            {polygons[activePolygonIndex].isFinished && (
              <FaCheckCircle className="ml-2 size-5" />
            )}
          </div>
          <PolygonEditControls
            polygons={polygons}
            setPolygons={setPolygons}
            activePolygonIndex={activePolygonIndex}
            snapPoints={snapPoints}
            setSnapPoints={setSnapPoints}
          />
        </div>
      )}
      <div className="mb-3 text-sm text-muted-foreground">
        {t("masksAndZones.zones.clickDrawPolygon")}
      </div>

      <Separator className="my-3 bg-secondary" />

      <Form {...form}>
        <form onSubmit={form.handleSubmit(onSubmit)} className="mt-2 space-y-6">
          <NameAndIdFields
            type="zone"
            control={form.control}
            nameField="friendly_name"
            idField="name"
            idVisible={(polygon && polygon.name.length > 0) ?? false}
            nameLabel={t("masksAndZones.zones.name.title")}
            nameDescription={t("masksAndZones.zones.name.tips")}
            placeholderName={t("masksAndZones.zones.name.inputPlaceHolder")}
          />

          <Separator className="my-2 flex bg-secondary" />
          <div className="space-y-4 border rounded-lg p-3 bg-card/50">
            <FormField
              control={form.control}
              name="intrusion_enabled"
              render={({ field }) => (
                <FormItem className="flex items-center justify-between">
                  <div>
                    <FormLabel className="text-base">Intrusion Detection</FormLabel>
                    <FormDescription>Detect entry immediately</FormDescription>
                  </div>
                  <FormControl>
                    <Switch checked={field.value} onCheckedChange={field.onChange} />
                  </FormControl>
                </FormItem>
              )}
            />
            {form.watch("intrusion_enabled") && (
              <div className="space-y-4 pt-2">
                <FormField
                  control={form.control}
                  name="inertia"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>{t("masksAndZones.zones.inertia.title")}</FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2 hover:bg-accent hover:text-accent-foreground dark:[color-scheme:dark]"
                          placeholder="3"
                          {...field}
                        />
                      </FormControl>
                      <FormDescription>
                        <Trans ns="views/settings">
                          masksAndZones.zones.inertia.desc
                        </Trans>
                      </FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormItem>
                  <FormLabel>Intrusion Objects</FormLabel>
                  <FormDescription>Objects that trigger intrusion alerts</FormDescription>
                  <ZoneObjectSelector
                    camera={polygon.camera}
                    zoneName={polygon.name}
                    selectedLabels={form.watch("intrusion_objects") ?? []}
                    updateLabelFilter={(objects) => {
                      form.setValue("intrusion_objects", objects ?? []);
                    }}
                  />
                </FormItem>
              </div>
            )}
          </div>

          <Separator className="my-2 flex bg-secondary" />
          <div className="space-y-4 border rounded-lg p-3 bg-card/50">
            <FormField
              control={form.control}
              name="loitering_enabled"
              render={({ field }) => (
                <FormItem className="flex items-center justify-between">
                  <div>
                    <FormLabel className="text-base">Loitering Detection</FormLabel>
                    <FormDescription>Detect objects dwelling in the zone</FormDescription>
                  </div>
                  <FormControl>
                    <Switch checked={field.value} onCheckedChange={field.onChange} />
                  </FormControl>
                </FormItem>
              )}
            />
            {form.watch("loitering_enabled") && (
              <div className="space-y-4 pt-2">
                <FormField
                  control={form.control}
                  name="loitering_time"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        {t("masksAndZones.zones.loiteringTime.title")}
                      </FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2 hover:bg-accent hover:text-accent-foreground dark:[color-scheme:dark]"
                          placeholder="15"
                          {...field}
                        />
                      </FormControl>
                      <FormDescription>
                        <Trans ns="views/settings">
                          masksAndZones.zones.loiteringTime.desc
                        </Trans>
                      </FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <div className="grid grid-cols-2 gap-3">
                  <FormField
                    control={form.control}
                    name="grace_seconds"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Grace (sec)</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="5" {...field} />
                        </FormControl>
                        <FormDescription>Tolerate brief tracker gaps before resetting dwell</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="cooldown_seconds"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Cooldown (sec)</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="120" {...field} />
                        </FormControl>
                        <FormDescription>Min time between loitering alerts</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="min_score"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Min confidence</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="0.5" {...field} />
                        </FormControl>
                        <FormDescription>0.0 – 1.0 detection score gate</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="zone_weight"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Zone risk weight</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="0.25" {...field} />
                        </FormControl>
                        <FormDescription>Higher = more critical area (0–1)</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
                <FormField
                  control={form.control}
                  name="after_hours_boost"
                  render={({ field }) => (
                    <FormItem className="flex items-center justify-between">
                      <div>
                        <FormLabel>After-hours boost</FormLabel>
                        <FormDescription>Raise risk score outside business hours</FormDescription>
                      </div>
                      <FormControl>
                        <Switch checked={field.value} onCheckedChange={field.onChange} />
                      </FormControl>
                    </FormItem>
                  )}
                />
                {form.watch("after_hours_boost") && (
                  <div className="grid grid-cols-2 gap-3">
                    <FormField
                      control={form.control}
                      name="business_hours_start"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Business start (hour)</FormLabel>
                          <FormControl>
                            <Input className="text-md w-full border border-input bg-background p-2" placeholder="8" {...field} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="business_hours_end"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Business end (hour)</FormLabel>
                          <FormControl>
                            <Input className="text-md w-full border border-input bg-background p-2" placeholder="18" {...field} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                  </div>
                )}
                <FormField
                  control={form.control}
                  name="identity_enabled"
                  render={({ field }) => (
                    <FormItem className="flex items-center justify-between">
                      <div>
                        <FormLabel>Identity allow / deny</FormLabel>
                        <FormDescription>
                          Use face library names to suppress staff or escalate watchlist
                        </FormDescription>
                      </div>
                      <FormControl>
                        <Switch checked={field.value} onCheckedChange={field.onChange} />
                      </FormControl>
                    </FormItem>
                  )}
                />
                {form.watch("identity_enabled") && (
                  <div className="space-y-3">
                    <FormField
                      control={form.control}
                      name="allow_identities"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Allow list (comma-separated)</FormLabel>
                          <FormControl>
                            <Input
                              className="text-md w-full border border-input bg-background p-2"
                              placeholder="Ali, Sara"
                              {...field}
                            />
                          </FormControl>
                          <FormDescription>Trusted faces — suppress or downgrade</FormDescription>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="deny_identities"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Deny / watchlist (comma-separated)</FormLabel>
                          <FormControl>
                            <Input
                              className="text-md w-full border border-input bg-background p-2"
                              placeholder="suspect_a"
                              {...field}
                            />
                          </FormControl>
                          <FormDescription>Forces critical loitering when matched</FormDescription>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="allow_mode"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Allow-list mode</FormLabel>
                          <FormControl>
                            <select
                              className="text-md w-full rounded-md border border-input bg-background p-2"
                              value={field.value}
                              onChange={field.onChange}
                            >
                              <option value="suppress">Suppress alerts</option>
                              <option value="downgrade">Downgrade to info</option>
                            </select>
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="unknown_boost"
                      render={({ field }) => (
                        <FormItem className="flex items-center justify-between">
                          <div>
                            <FormLabel>Boost unknown faces</FormLabel>
                            <FormDescription>Raise risk when unrecognized</FormDescription>
                          </div>
                          <FormControl>
                            <Switch checked={field.value} onCheckedChange={field.onChange} />
                          </FormControl>
                        </FormItem>
                      )}
                    />
                  </div>
                )}
                <FormField
                  control={form.control}
                  name="adaptive_enabled"
                  render={({ field }) => (
                    <FormItem className="flex items-center justify-between">
                      <div>
                        <FormLabel>Adaptive thresholds</FormLabel>
                        <FormDescription>
                          Stretch cooldown and suppress info when the zone is busy
                        </FormDescription>
                      </div>
                      <FormControl>
                        <Switch checked={field.value} onCheckedChange={field.onChange} />
                      </FormControl>
                    </FormItem>
                  )}
                />
                {form.watch("adaptive_enabled") && (
                  <div className="grid grid-cols-2 gap-3">
                    <FormField
                      control={form.control}
                      name="adaptive_busy_threshold"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Busy threshold</FormLabel>
                          <FormControl>
                            <Input className="text-md w-full border border-input bg-background p-2" placeholder="5" {...field} />
                          </FormControl>
                          <FormDescription>Accepts / hour to mark busy</FormDescription>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="adaptive_cooldown_scale"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Cooldownoldown scale</FormLabel>
                          <FormControl>
                            <Input className="text-md w-full border border-input bg-background p-2" placeholder="1.5" {...field} />
                          </FormControl>
                          <FormDescription>Multiply cooldown when busy</FormDescription>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="adaptive_suppress_info_when_busy"
                      render={({ field }) => (
                        <FormItem className="col-span-2 flex items-center justify-between">
                          <div>
                            <FormLabel>Suppress info when busy</FormLabel>
                            <FormDescription>Only elevated/critical while hot</FormDescription>
                          </div>
                          <FormControl>
                            <Switch checked={field.value} onCheckedChange={field.onChange} />
                          </FormControl>
                        </FormItem>
                      )}
                    />
                  </div>
                )}
                <FormItem>
                  <FormLabel>Loitering Objects</FormLabel>
                  <FormDescription>Objects that trigger loitering alerts</FormDescription>
                  <ZoneObjectSelector
                    camera={polygon.camera}
                    zoneName={polygon.name}
                    selectedLabels={form.watch("loitering_objects") ?? []}
                    updateLabelFilter={(objects) => {
                      form.setValue("loitering_objects", objects ?? []);
                    }}
                  />
                </FormItem>
              </div>
            )}
          </div>

          <Separator className="my-2 flex bg-secondary" />
          <div className="space-y-4 border rounded-lg p-3 bg-card/50">
            <FormField
              control={form.control}
              name="abandoned_enabled"
              render={({ field }) => (
                <FormItem className="flex items-center justify-between">
                  <div>
                    <FormLabel className="text-base">Abandoned Bag Detection</FormLabel>
                    <FormDescription>
                      Alert when a bag/suitcase stays unattended in this zone
                    </FormDescription>
                  </div>
                  <FormControl>
                    <Switch checked={field.value} onCheckedChange={field.onChange} />
                  </FormControl>
                </FormItem>
              )}
            />
            {form.watch("abandoned_enabled") && (
              <div className="space-y-4 pt-2">
                <FormField
                  control={form.control}
                  name="abandoned_unattended_time"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Unattended time (seconds)</FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2"
                          placeholder="5"
                          {...field}
                        />
                      </FormControl>
                      <FormDescription>
                        How long a bag must be alone before an abandoned alert
                      </FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="abandoned_distance_threshold"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Owner distance threshold (px)</FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2"
                          placeholder="100"
                          {...field}
                        />
                      </FormControl>
                      <FormDescription>
                        Max person-to-bag distance to count as attended (~1080p)
                      </FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="abandoned_cooldown_seconds"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Cooldownoldown (seconds)</FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2"
                          placeholder="120"
                          {...field}
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
            )}

            <FormField
              control={form.control}
              name="theft_enabled"
              render={({ field }) => (
                <FormItem className="flex items-center justify-between">
                  <div>
                    <FormLabel className="text-base">Theft Detection</FormLabel>
                    <FormDescription>Detect asset removal and theft</FormDescription>
                  </div>
                  <FormControl>
                    <Switch checked={field.value} onCheckedChange={field.onChange} />
                  </FormControl>
                </FormItem>
              )}
            />
            {form.watch("theft_enabled") && (
              <div className="space-y-4 pt-2">
                <div className="grid grid-cols-2 gap-3">
                  <FormField
                    control={form.control}
                    name="association_inertia"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Association Inertia (frames)</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="5" {...field} />
                        </FormControl>
                        <FormDescription>Frames person stays near asset to pair</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="association_distance_ratio"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Association Distance Ratio</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="0.18" {...field} />
                        </FormControl>
                        <FormDescription>Max pairing distance (fraction of frame diagonal)</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="carry_confirm_seconds"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Carry Confirm (sec)</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="2.0" {...field} />
                        </FormControl>
                        <FormDescription>Seconds of motion to confirm carrying</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="missing_verify_seconds"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Missing Verify (sec)</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="5.0" {...field} />
                        </FormControl>
                        <FormDescription>Wait before alert if asset disappears</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="theft_cooldown_seconds"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Cooldown (sec)</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="120" {...field} />
                        </FormControl>
                        <FormDescription>Min seconds between theft alerts</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="theft_min_score"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Min Score</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="0.5" {...field} />
                        </FormControl>
                        <FormDescription>Min object score for detection</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="theft_zone_weight"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Zone risk weight</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="0.4" {...field} />
                        </FormControl>
                        <FormDescription>Criticality of this zone (0–1)</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="theft_min_risk_score"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Min Risk Score</FormLabel>
                        <FormControl>
                          <Input className="text-md w-full border border-input bg-background p-2" placeholder="0.55" {...field} />
                        </FormControl>
                        <FormDescription>Min risk to trigger alert</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
                <FormField
                  control={form.control}
                  name="theft_after_hours_boost"
                  render={({ field }) => (
                    <FormItem className="flex items-center justify-between">
                      <div>
                        <FormLabel>After-hours boost</FormLabel>
                        <FormDescription>Raise risk score outside business hours</FormDescription>
                      </div>
                      <FormControl>
                        <Switch checked={field.value} onCheckedChange={field.onChange} />
                      </FormControl>
                    </FormItem>
                  )}
                />
                {form.watch("theft_after_hours_boost") && (
                  <div className="grid grid-cols-2 gap-3">
                    <FormField
                      control={form.control}
                      name="theft_business_hours_start"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Business start (hour)</FormLabel>
                          <FormControl>
                            <Input className="text-md w-full border border-input bg-background p-2" placeholder="8" {...field} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="theft_business_hours_end"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>Business end (hour)</FormLabel>
                          <FormControl>
                            <Input className="text-md w-full border border-input bg-background p-2" placeholder="18" {...field} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                  </div>
                )}
                <FormField
                  control={form.control}
                  name="exit_zones"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Exit Zones (comma-separated)</FormLabel>
                      <FormControl>
                        <Input className="text-md w-full border border-input bg-background p-2" placeholder="exit_door" {...field} />
                      </FormControl>
                      <FormDescription>Zones that count as exit destinations</FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="suppress_zones"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Suppress Zones (comma-separated)</FormLabel>
                      <FormControl>
                        <Input className="text-md w-full border border-input bg-background p-2" placeholder="checkout" {...field} />
                      </FormControl>
                      <FormDescription>Zones that suppress theft alerts</FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormItem>
                  <FormLabel>Protected Assets</FormLabel>
                  <FormDescription>Objects to protect from removal</FormDescription>
                  <ZoneObjectSelector
                    camera={polygon.camera}
                    zoneName={polygon.name}
                    selectedLabels={form.watch("theft_assets") ?? []}
                    updateLabelFilter={(objects) => {
                      form.setValue("theft_assets", objects ?? []);
                    }}
                    isAssetSelector={true}
                  />
                </FormItem>
              </div>
            )}
          </div>

          <Separator className="my-2 flex bg-secondary" />
          <FormField
            control={form.control}
            name="speedEstimation"
            render={({ field }) => (
              <FormItem>
                <div className="flex items-center space-x-2">
                  <FormControl>
                    <div className="my-2.5 flex w-full items-center justify-between">
                      <FormLabel
                        className="cursor-pointer text-primary"
                        htmlFor="allLabels"
                      >
                        {t("masksAndZones.zones.speedEstimation.title")}
                      </FormLabel>
                      <Switch
                        checked={field.value}
                        onCheckedChange={(checked) => {
                          if (
                            checked &&
                            polygons &&
                            activePolygonIndex &&
                            polygons[activePolygonIndex].points.length !== 4
                          ) {
                            toast.error(
                              t(
                                "masksAndZones.zones.speedThreshold.toast.error.pointLengthError",
                              ),
                            );
                            return;
                          }
                          const loiteringTime =
                            form.getValues("loitering_time");

                          if (checked && loiteringTime && loiteringTime > 0) {
                            toast.error(
                              t(
                                "masksAndZones.zones.speedThreshold.toast.error.loiteringTimeError",
                              ),
                            );
                          }
                          field.onChange(checked);
                        }}
                      />
                    </div>
                  </FormControl>
                </div>
                <FormDescription>
                  {t("masksAndZones.zones.speedEstimation.desc")}
                  <div className="mt-2 flex items-center text-primary">
                    <Link
                      to={getLocaleDocUrl(
                        "configuration/zones#speed-estimation",
                      )}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline"
                    >
                      {t("readTheDocumentation", { ns: "common" })}
                      <LuExternalLink className="ml-2 inline-flex size-3" />
                    </Link>
                  </div>
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />

          {form.watch("speedEstimation") &&
            polygons &&
            activePolygonIndex !== undefined &&
            polygons[activePolygonIndex].points.length === 4 && (
              <>
                <FormField
                  control={form.control}
                  name="lineA"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        {t(
                          "masksAndZones.zones.speedEstimation.lineADistance",
                          {
                            unit:
                              config?.ui.unit_system == "imperial"
                                ? t("unit.length.feet", { ns: "common" })
                                : t("unit.length.meters", { ns: "common" }),
                          },
                        )}
                      </FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2 hover:bg-accent hover:text-accent-foreground dark:[color-scheme:dark]"
                          {...field}
                          onFocus={() => setActiveLine(1)}
                          onBlur={() => setActiveLine(undefined)}
                        />
                      </FormControl>
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="lineB"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        {t(
                          "masksAndZones.zones.speedEstimation.lineBDistance",
                          {
                            unit:
                              config?.ui.unit_system == "imperial"
                                ? t("unit.length.feet", { ns: "common" })
                                : t("unit.length.meters", { ns: "common" }),
                          },
                        )}
                      </FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2 hover:bg-accent hover:text-accent-foreground dark:[color-scheme:dark]"
                          {...field}
                          onFocus={() => setActiveLine(2)}
                          onBlur={() => setActiveLine(undefined)}
                        />
                      </FormControl>
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="lineC"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        {t(
                          "masksAndZones.zones.speedEstimation.lineCDistance",
                          {
                            unit:
                              config?.ui.unit_system == "imperial"
                                ? t("unit.length.feet", { ns: "common" })
                                : t("unit.length.meters", { ns: "common" }),
                          },
                        )}
                      </FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2 hover:bg-accent hover:text-accent-foreground dark:[color-scheme:dark]"
                          {...field}
                          onFocus={() => setActiveLine(3)}
                          onBlur={() => setActiveLine(undefined)}
                        />
                      </FormControl>
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="lineD"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        {t(
                          "masksAndZones.zones.speedEstimation.lineDDistance",
                          {
                            unit:
                              config?.ui.unit_system == "imperial"
                                ? t("unit.length.feet", { ns: "common" })
                                : t("unit.length.meters", { ns: "common" }),
                          },
                        )}
                      </FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2 hover:bg-accent hover:text-accent-foreground dark:[color-scheme:dark]"
                          {...field}
                          onFocus={() => setActiveLine(4)}
                          onBlur={() => setActiveLine(undefined)}
                        />
                      </FormControl>
                    </FormItem>
                  )}
                />

                <Separator className="my-2 flex bg-secondary" />
                <FormField
                  control={form.control}
                  name="speed_threshold"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        {t("masksAndZones.zones.speedThreshold.title", {
                          ns: "views/settings",
                          unit:
                            config?.ui.unit_system == "imperial"
                              ? t("unit.speed.mph", { ns: "common" })
                              : t("unit.speed.kph", { ns: "common" }),
                        })}
                      </FormLabel>
                      <FormControl>
                        <Input
                          className="text-md w-full border border-input bg-background p-2 hover:bg-accent hover:text-accent-foreground dark:[color-scheme:dark]"
                          {...field}
                        />
                      </FormControl>
                      <FormDescription>
                        {t("masksAndZones.zones.speedThreshold.desc")}
                      </FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </>
            )}

          <FormField
            control={form.control}
            name="isFinished"
            render={() => (
              <FormItem>
                <FormMessage />
              </FormItem>
            )}
          />
          <div className="flex flex-row gap-2 pt-5">
            <Button
              className="flex flex-1"
              aria-label={t("button.cancel", { ns: "common" })}
              onClick={onCancel}
            >
              {t("button.cancel", { ns: "common" })}
            </Button>
            <Button
              variant="select"
              disabled={isLoading}
              className="flex flex-1"
              aria-label={t("button.save", { ns: "common" })}
              type="submit"
            >
              {isLoading ? (
                <div className="flex flex-row items-center gap-2">
                  <ActivityIndicator />
                  <span>{t("button.saving", { ns: "common" })}</span>
                </div>
              ) : (
                t("button.save", { ns: "common" })
              )}
            </Button>
          </div>
        </form>
      </Form>
    </>
  );
}

type ZoneObjectSelectorProps = {
  camera: string;
  zoneName: string;
  selectedLabels: string[];
  updateLabelFilter: (labels: string[] | undefined) => void;
  isAssetSelector?: boolean;
};

export function ZoneObjectSelector({
  camera,
  zoneName,
  selectedLabels,
  updateLabelFilter,
  isAssetSelector = false,
}: ZoneObjectSelectorProps) {
  const { t } = useTranslation(["views/settings"]);
  const { data: config } = useSWR<FrigateConfig>("config");

  const attributeLabels = useMemo(() => {
    if (!config) {
      return [];
    }

    return getAttributeLabels(config);
  }, [config]);

  const cameraConfig = useMemo(() => {
    if (config && camera) {
      return config.cameras[camera];
    }
  }, [config, camera]);

  const allLabels = useMemo<string[]>(() => {
    if (!cameraConfig || !config) {
      return [];
    }

    const labels = new Set<string>();

    cameraConfig.objects.track.forEach((label) => {
      if (!attributeLabels.includes(label)) {
        labels.add(label);
      }
    });

    if (isAssetSelector) {
      if (config.model?.colormap) {
        Object.keys(config.model.colormap).forEach((label) => {
          if (!attributeLabels.includes(label)) {
            labels.add(label);
          }
        });
      } else {
        const defaultAssets = [
          "backpack",
          "handbag",
          "suitcase",
          "laptop",
          "cell phone",
          "briefcase",
        ];
        defaultAssets.forEach((label) => labels.add(label));
      }
    }

    if (zoneName) {
      if (cameraConfig.zones[zoneName]) {
        cameraConfig.zones[zoneName].objects.forEach((label) => {
          if (!attributeLabels.includes(label)) {
            labels.add(label);
          }
        });
      }
    }

    return [...labels].sort() || [];
  }, [config, cameraConfig, attributeLabels, zoneName, isAssetSelector]);

  const [currentLabels, setCurrentLabels] = useState<string[] | undefined>(
    selectedLabels,
  );

  useEffect(() => {
    updateLabelFilter(currentLabels);
    // we know that these deps are correct
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentLabels]);

  return (
    <>
      <div className="scrollbar-container h-auto overflow-y-auto overflow-x-hidden">
        <div className="my-2.5 flex items-center justify-between">
          <Label className="cursor-pointer text-primary" htmlFor="allLabels">
            {t("masksAndZones.zones.allObjects")}
          </Label>
          <Switch
            className="ml-1"
            id="allLabels"
            checked={!currentLabels?.length}
            onCheckedChange={(isChecked) => {
              if (isChecked) {
                setCurrentLabels([]);
              }
            }}
          />
        </div>
        <Separator />
        <div className="my-2.5 flex flex-col gap-2.5">
          {allLabels.map((item) => (
            <div key={item} className="flex items-center justify-between">
              <Label
                className="w-full cursor-pointer text-primary smart-capitalize"
                htmlFor={item}
              >
                {getTranslatedLabel(item)}
              </Label>
              <Switch
                key={item}
                className="ml-1"
                id={item}
                checked={currentLabels?.includes(item) ?? false}
                onCheckedChange={(isChecked) => {
                  if (isChecked) {
                    const updatedLabels = currentLabels
                      ? [...currentLabels]
                      : [];

                    updatedLabels.push(item);
                    setCurrentLabels(updatedLabels);
                  } else {
                    const updatedLabels = currentLabels
                      ? [...currentLabels]
                      : [];

                    // can not deselect the last item unless it is the asset selector
                    if (isAssetSelector || updatedLabels.length > 1) {
                      updatedLabels.splice(updatedLabels.indexOf(item), 1);
                      setCurrentLabels(updatedLabels);
                    }
                  }
                }}
              />
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
