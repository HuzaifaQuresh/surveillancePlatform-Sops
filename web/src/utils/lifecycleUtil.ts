import { TrackingDetailsSequence } from "@/types/timeline";
import { t } from "i18next";
import { getTranslatedLabel } from "./i18n";
import { capitalizeFirstLetter, formatList } from "./stringUtil";

function lifecycleText(
  key: string,
  options: Record<string, unknown>,
  fallback: string,
) {
  const translated = t(`trackingDetails.lifecycleItemDesc.${key}`, {
    ns: "views/explore",
    ...options,
  });
  // parseMissingKeyHandler returns title-cased key fragments like "Intrusion"
  // when the explore namespace has not finished loading yet.
  if (
    !translated ||
    translated === `trackingDetails.lifecycleItemDesc.${key}` ||
    translated === key ||
    translated.toLowerCase() === key.replaceAll("_", " ")
  ) {
    return fallback;
  }
  return translated;
}

export function getLifecycleItemDescription(
  lifecycleItem: TrackingDetailsSequence,
) {
  const rawLabel = Array.isArray(lifecycleItem.data.sub_label)
    ? lifecycleItem.data.sub_label[0]
    : lifecycleItem.data.sub_label || lifecycleItem.data.label;

  const label = lifecycleItem.data.sub_label
    ? capitalizeFirstLetter(rawLabel)
    : getTranslatedLabel(rawLabel);

  const zones = formatList(
    lifecycleItem.data.zones_friendly_names ?? lifecycleItem.data.zones ?? [],
  );

  switch (lifecycleItem.class_type) {
    case "visible":
      return lifecycleText("visible", { label }, `${label} detected`);
    case "entered_zone":
      return lifecycleText(
        "entered_zone",
        { label, zones },
        `${label} entered zone`,
      );
    case "loitering":
      return lifecycleText("loitering", { label, zones }, "Loitering occurred");
    case "fire":
    case "smoke":
    case "fire_smoke":
      return `${label} hazard confirmed in ${zones}`;
    case "intrusion":
      return lifecycleText(
        "intrusion",
        { label, zones },
        `${label} intrusion`,
      );
    case "abandoned":
      return lifecycleText(
        "abandoned",
        { label, zones },
        `${label} abandoned in ${zones}`,
      );
    case "theft":
      return lifecycleText(
        "theft",
        { label, zones },
        `${label} theft in ${zones}`,
      );
    case "left_zone":
      return lifecycleText("left_zone", { label, zones }, `${label} left`);
    case "active":
      return lifecycleText("active", { label }, `${label} became active`);
    case "stationary":
      return lifecycleText(
        "stationary",
        { label },
        `${label} became stationary`,
      );
    case "attribute": {
      let title = "";
      if (
        lifecycleItem.data.attribute == "face" ||
        lifecycleItem.data.attribute == "license_plate"
      ) {
        title = lifecycleText(
          "attribute.faceOrLicense_plate",
          {
            label,
            attribute: getTranslatedLabel(
              lifecycleItem.data.attribute.replaceAll("_", " "),
            ),
          },
          `${getTranslatedLabel(lifecycleItem.data.attribute.replaceAll("_", " "))} detected for ${label}`,
        );
      } else {
        title = lifecycleText(
          "attribute.other",
          {
            label: lifecycleItem.data.label,
            attribute: getTranslatedLabel(
              lifecycleItem.data.attribute.replaceAll("_", " "),
            ),
          },
          `${lifecycleItem.data.label} recognized as ${getTranslatedLabel(lifecycleItem.data.attribute.replaceAll("_", " "))}`,
        );
      }
      return title;
    }
    case "gone":
      return lifecycleText("gone", { label }, `${label} left`);
    case "heard":
      return lifecycleText("heard", { label }, `${label} heard`);
    case "external":
      return lifecycleText("external", { label }, `${label} detected`);
  }
}
