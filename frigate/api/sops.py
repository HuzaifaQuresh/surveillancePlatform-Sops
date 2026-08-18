"""SOP Management API routes for querying and toggling SOP rules."""

from __future__ import annotations

import glob
import os
from typing import Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator

from frigate.api.auth import allow_any_authenticated, get_current_user
from frigate.api.defs.tags import Tags
from frigate.behavior.sop_router import (
    _module_from_path,
    get_sop_router,
    parse_enabled,
    resolve_sops_dir,
    set_sop_enabled_in_file,
)

router = APIRouter(tags=[Tags.review])

_NO_CACHE = {"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"}


class ToggleSOPRequest(BaseModel):
    enabled: bool

    @field_validator("enabled", mode="before")
    @classmethod
    def _coerce_enabled(cls, value):
        return parse_enabled(value, False)


def _get_sops_dir() -> str:
    return resolve_sops_dir()


def _iter_sop_files(sops_dir: str) -> list[str]:
    if not os.path.isdir(sops_dir):
        return []
    return glob.glob(os.path.join(sops_dir, "**", "*.yaml"), recursive=True) + glob.glob(
        os.path.join(sops_dir, "**", "*.yml"), recursive=True
    )


def _load_sop_file(filepath: str) -> dict | None:
    try:
        with open(filepath, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
        if data and isinstance(data, dict) and data.get("sop_id"):
            return data
    except Exception:
        return None
    return None


def _serialize_sop(data: dict, filepath: str, sops_dir: str) -> dict:
    module = _module_from_path(sops_dir, filepath)
    actions = data.get("actions") or {}
    return {
        "sop_id": str(data.get("sop_id")),
        "title": data.get("title", data.get("sop_id")),
        "description": data.get("description") or "",
        "category": data.get("category") or module or "general",
        "module": module,
        "severity": data.get("severity", "info"),
        "enabled": parse_enabled(data.get("enabled"), True),
        "module_engine": data.get("module_engine") or module or "intrusion",
        "parameters": data.get("parameters") or {},
        "actions": {
            **actions,
            "trigger_alert": parse_enabled(actions.get("trigger_alert"), True),
            "ui_badge_color": actions.get("ui_badge_color", "#EF4444"),
            "widen_bbox": parse_enabled(actions.get("widen_bbox"), False),
        },
        "filepath": filepath,
    }


def _find_sop_file(sops_dir: str, sop_id: str) -> tuple[str | None, dict | None]:
    wanted = str(sop_id).strip()
    for filepath in _iter_sop_files(sops_dir):
        if not _module_from_path(sops_dir, filepath):
            continue
        data = _load_sop_file(filepath)
        if data and str(data.get("sop_id")).strip() == wanted:
            return filepath, data
    return None, None


@router.get(
    "/sops",
    dependencies=[Depends(allow_any_authenticated())],
)
async def list_sops(
    category: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """List SOP rules from config/sops/<module>/*.yaml (live file state)."""
    if isinstance(current_user, JSONResponse):
        return current_user

    sops_dir = _get_sops_dir()
    results = []
    for filepath in _iter_sop_files(sops_dir):
        data = _load_sop_file(filepath)
        if not data:
            continue
        if not _module_from_path(sops_dir, filepath):
            continue
        cat = data.get("category") or _module_from_path(sops_dir, filepath)
        if category and category.lower() != str(cat).lower():
            continue
        results.append(_serialize_sop(data, filepath, sops_dir))

    results.sort(key=lambda item: (item["category"], item["sop_id"]))
    get_sop_router().reload_sops()
    return JSONResponse(
        content={
            "sops": results,
            "total": len(results),
            "enabled": sum(1 for item in results if item["enabled"]),
            "sops_dir": sops_dir,
        },
        headers=_NO_CACHE,
    )


@router.post(
    "/sops/reload",
    dependencies=[Depends(allow_any_authenticated())],
)
async def reload_sops(current_user: dict = Depends(get_current_user)):
    """Force the in-process SOP router to rescan YAML files."""
    if isinstance(current_user, JSONResponse):
        return current_user
    count = get_sop_router().reload_sops()
    return JSONResponse(
        content={
            "status": "success",
            "loaded": count,
            "sops_dir": get_sop_router().sops_dir,
        },
        headers=_NO_CACHE,
    )


@router.post(
    "/sops/{sop_id}/toggle",
    dependencies=[Depends(allow_any_authenticated())],
)
async def toggle_sop(
    sop_id: str,
    payload: ToggleSOPRequest,
    current_user: dict = Depends(get_current_user),
):
    """Enable or disable an SOP by editing its YAML enabled: line, then reload."""
    if isinstance(current_user, JSONResponse):
        return current_user

    sops_dir = _get_sops_dir()
    target_file, target_data = _find_sop_file(sops_dir, sop_id)
    if not target_file or target_data is None:
        raise HTTPException(status_code=404, detail=f"SOP rule {sop_id} not found.")

    try:
        updated = set_sop_enabled_in_file(target_file, payload.enabled)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to write SOP file {target_file}: {exc}",
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update SOP file: {exc}")

    get_sop_router().reload_sops()

    return JSONResponse(
        content={
            "status": "success",
            "sop_id": str(updated.get("sop_id") or sop_id),
            "enabled": parse_enabled(updated.get("enabled"), payload.enabled),
            "sop": _serialize_sop(updated, target_file, sops_dir),
            "message": (
                f"SOP {sop_id} updated to "
                f"{'enabled' if payload.enabled else 'disabled'}."
            ),
        },
        headers=_NO_CACHE,
    )
