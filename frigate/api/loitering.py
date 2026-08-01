"""Loitering analytics APIs for enterprise SOC dashboards."""

from __future__ import annotations

import datetime
from collections import Counter
from typing import Any, List

from fastapi import APIRouter
from fastapi.params import Depends
from fastapi.responses import JSONResponse
from peewee import operator
from functools import reduce

from frigate.api.auth import allow_any_authenticated, get_allowed_cameras_for_filter, get_current_user
from frigate.api.defs.tags import Tags
from frigate.models import ReviewSegment
from frigate.review.types import SeverityEnum

router = APIRouter(tags=[Tags.review])


def _safe_meta(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    meta = data.get("metadata")
    return meta if isinstance(meta, dict) else {}


@router.get(
    "/loitering/stats",
    dependencies=[Depends(allow_any_authenticated())],
)
async def loitering_stats(
    hours: int = 24,
    current_user: dict = Depends(get_current_user),
    allowed_cameras: List[str] = Depends(get_allowed_cameras_for_filter),
):
    """Aggregate verified loitering reviews for operational analytics."""
    if isinstance(current_user, JSONResponse):
        return current_user

    hours = max(1, min(hours, 168))  # 1h .. 7d
    after = (datetime.datetime.now() - datetime.timedelta(hours=hours)).timestamp()

    clauses = [
        ReviewSegment.start_time >= after,
        ReviewSegment.severity == SeverityEnum.loitering,
        ReviewSegment.camera << allowed_cameras,
    ]

    rows = (
        ReviewSegment.select(
            ReviewSegment.id,
            ReviewSegment.camera,
            ReviewSegment.start_time,
            ReviewSegment.end_time,
            ReviewSegment.data,
        )
        .where(reduce(operator.and_, clauses))
        .order_by(ReviewSegment.start_time.desc())
        .dicts()
    )

    total = 0
    by_level: Counter[str] = Counter()
    by_camera: Counter[str] = Counter()
    by_zone: Counter[str] = Counter()
    by_identity: Counter[str] = Counter()
    by_hour: Counter[int] = Counter()
    risk_scores: list[float] = []
    dwell_seconds: list[float] = []
    after_hours_count = 0
    adaptive_busy_count = 0
    recent: list[dict[str, Any]] = []

    for row in rows:
        total += 1
        data = row.get("data") or {}
        meta = _safe_meta(data)
        level = str(meta.get("alert_level") or "info")
        by_level[level] += 1
        by_camera[row["camera"]] += 1
        identity = str(meta.get("identity") or "unknown")
        by_identity[identity] += 1

        zones = data.get("zones") or []
        if isinstance(zones, list):
            for z in zones:
                by_zone[str(z)] += 1
        zone_meta = meta.get("zone")
        if zone_meta and zone_meta not in zones:
            by_zone[str(zone_meta)] += 1

        hour = datetime.datetime.fromtimestamp(row["start_time"]).hour
        by_hour[hour] += 1

        if meta.get("after_hours"):
            after_hours_count += 1
        if meta.get("adaptive_busy"):
            adaptive_busy_count += 1

        try:
            risk_scores.append(float(meta.get("risk_score") or 0))
        except (TypeError, ValueError):
            pass
        try:
            dwell_seconds.append(float(meta.get("dwell_seconds") or 0))
        except (TypeError, ValueError):
            pass

        if len(recent) < 10:
            recent.append(
                {
                    "id": row["id"],
                    "camera": row["camera"],
                    "start_time": row["start_time"],
                    "alert_level": level,
                    "risk_score": meta.get("risk_score"),
                    "dwell_seconds": meta.get("dwell_seconds"),
                    "zone": meta.get("zone") or (zones[0] if zones else None),
                    "identity": identity,
                    "reason_codes": meta.get("reason_codes") or [],
                    "thumb_path": None,
                }
            )

    def avg(values: list[float]) -> float | None:
        if not values:
            return None
        return round(sum(values) / len(values), 3)

    hourly = [{"hour": h, "count": by_hour.get(h, 0)} for h in range(24)]

    return JSONResponse(
        content={
            "window_hours": hours,
            "total": total,
            "by_alert_level": {
                "info": by_level.get("info", 0),
                "elevated": by_level.get("elevated", 0),
                "critical": by_level.get("critical", 0),
            },
            "by_camera": [
                {"camera": cam, "count": count}
                for cam, count in by_camera.most_common(20)
            ],
            "by_zone": [
                {"zone": zone, "count": count}
                for zone, count in by_zone.most_common(20)
            ],
            "by_identity": [
                {"identity": name, "count": count}
                for name, count in by_identity.most_common(20)
            ],
            "hourly": hourly,
            "avg_risk_score": avg(risk_scores),
            "avg_dwell_seconds": avg(dwell_seconds),
            "after_hours_count": after_hours_count,
            "adaptive_busy_count": adaptive_busy_count,
            "recent": recent,
        }
    )
