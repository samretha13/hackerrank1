"""Agent 3 Tooling: Creative copy, image metadata, and video segment inspection."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from app.database.repositories import (
    ChallengeRepository,
    pick_field,
    to_bool,
    to_float,
    to_int,
)
from app.models.decision_models import EvidenceRef

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi"}


def _fmt_mmss(sec: float) -> str:
    mins = int(sec // 60)
    rem = sec - mins * 60
    if abs(rem - round(rem)) < 0.05:
        return f"{mins:02d}:{int(round(rem)):02d}"
    return f"{mins:02d}:{rem:04.1f}"


def _inspect_real_image(path: Path) -> dict[str, Any]:
    """Read objective image properties from an existing disk file via Pillow."""
    try:
        with Image.open(path) as img:
            width, height = img.size
            fmt = img.format or path.suffix.lstrip(".").upper()
            mode = img.mode
            rgb = img.convert("RGB")
            stat = ImageStat.Stat(rgb)
            mean_rgb = [round(v, 1) for v in stat.mean]
            stddev_rgb = [round(v, 1) for v in stat.stddev]
            luminance = round(
                0.299 * stat.mean[0] + 0.587 * stat.mean[1] + 0.114 * stat.mean[2],
                1,
            )
            return {
                "inspected": True,
                "asset_kind": "image",
                "width_px": width,
                "height_px": height,
                "aspect_ratio": f"{width}:{height}" if height else None,
                "format": fmt,
                "color_mode": mode,
                "mean_rgb": mean_rgb,
                "contrast_stddev_rgb": stddev_rgb,
                "mean_luminance_0_255": luminance,
                "file_size_bytes": path.stat().st_size,
            }
    except Exception as exc:  # pragma: no cover
        return {
            "inspected": False,
            "asset_kind": "image",
            "inspection_error": str(exc),
        }


def inspect_creative_assets(
    repo: ChallengeRepository,
    case_id: str,
    bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect creative copy, metadata, real media files, and video segments."""
    data = bundle or repo.get_case_bundle(case_id)
    client_ads = data.get("client_ads", [])
    peer_ads = data.get("competitor_ads", [])
    video_segments = data.get("video_segment_metrics", [])
    deliveries = data.get("deliveries", [])

    # Map delivery_id -> ad_id so video_segment_metrics keyed by delivery_id link cleanly to ads
    deliv_to_ad: dict[str, str] = {}
    for d in deliveries:
        did = pick_field(d, "delivery_id", "id")
        aid = pick_field(d, "ad_id")
        if did is not None and aid is not None:
            deliv_to_ad[str(did)] = str(aid)

    segments_by_ad: dict[str, list[dict[str, Any]]] = defaultdict(list)
    segments_by_creative: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for seg in video_segments:
        aid = pick_field(seg, "ad_id")
        cid = pick_field(seg, "creative_id")
        did = pick_field(seg, "delivery_id")
        if aid is None and did is not None:
            aid = deliv_to_ad.get(str(did))
        if aid is not None:
            segments_by_ad[str(aid)].append(seg)
        if cid is not None:
            segments_by_creative[str(cid)].append(seg)

    evidence_refs: list[EvidenceRef] = []
    warnings: list[str] = []
    inspected_ads: list[dict[str, Any]] = []

    for ad in client_ads:
        ad_id = str(pick_field(ad, "ad_id", default="unknown"))
        creative_id = str(pick_field(ad, "creative_id", default=ad_id))
        headline = pick_field(ad, "headline", "title", "hook", default="")
        body_copy = pick_field(
            ad, "ad_copy", "body_copy", "copy", "description", "primary_text", default=""
        )
        offer = pick_field(ad, "offer", "promotion", "discount", default="")
        claims = pick_field(ad, "claims", "product_claims", "value_prop", default="")
        cta = pick_field(ad, "cta", "call_to_action", default="")
        copy_lang = pick_field(
            ad, "ad_copy_language", "copy_language", "language", default="unknown"
        )
        audience_lang = pick_field(ad, "audience_language", default="")
        creative_version = pick_field(ad, "creative_version", "version", default="v1")
        raw_media_path = pick_field(
            ad, "media_path", "asset_path", "file_path", "image_path", "video_path"
        )
        asset_type = str(
            pick_field(ad, "asset_type", "media_type", "format", default="")
        ).lower()
        if not asset_type:
            if raw_media_path and Path(str(raw_media_path)).suffix.lower() in VIDEO_EXTS:
                asset_type = "video"
            elif raw_media_path and Path(str(raw_media_path)).suffix.lower() in IMAGE_EXTS:
                asset_type = "image"
            else:
                asset_type = "text"

        visual_notes = pick_field(
            ad, "visual_description", "scene_notes", "image_description", "ocr_text", default=""
        )

        resolved_media = repo.resolve_media_path(raw_media_path)
        media_available = resolved_media is not None
        media_rel_path: str | None = None
        media_inspection: dict[str, Any] = {
            "inspected": False,
            "media_available_on_disk": False,
        }

        if resolved_media is not None:
            try:
                media_rel_path = str(
                    resolved_media.relative_to(repo.dataset_dir.resolve())
                ).replace("\\", "/")
            except ValueError:
                media_rel_path = resolved_media.name
            suffix = resolved_media.suffix.lower()
            if suffix in IMAGE_EXTS:
                media_inspection = {
                    **_inspect_real_image(resolved_media),
                    "media_available_on_disk": True,
                }
            elif suffix in VIDEO_EXTS:
                media_inspection = {
                    "inspected": True,
                    "asset_kind": "video",
                    "file_size_bytes": resolved_media.stat().st_size,
                    "extension": suffix,
                    "media_available_on_disk": True,
                }
            else:
                media_inspection = {
                    "inspected": True,
                    "asset_kind": asset_type or "file",
                    "file_size_bytes": resolved_media.stat().st_size,
                    "media_available_on_disk": True,
                }
        elif raw_media_path:
            warnings.append(
                f"Media file '{raw_media_path}' referenced by ad_id={ad_id} was not found on disk; not claimed as inspected."
            )

        raw_segs = segments_by_ad.get(ad_id) or segments_by_creative.get(creative_id) or []
        parsed_segs: list[dict[str, Any]] = []
        for s in raw_segs:
            start_ms = to_float(pick_field(s, "segment_start_ms"))
            end_ms = to_float(pick_field(s, "segment_end_ms"))
            if start_ms is not None and end_ms is not None:
                start_s = start_ms / 1000.0
                end_s = end_ms / 1000.0
            else:
                start_s = to_float(pick_field(s, "start_sec", "start_time", "segment_start"), 0.0) or 0.0
                end_s = to_float(pick_field(s, "end_sec", "end_time", "segment_end"), 0.0) or 0.0

            p_start = to_int(pick_field(s, "playbacks_at_start", "views", "impressions"))
            p_end = to_int(pick_field(s, "playbacks_at_end"))
            cta_clicks = to_int(pick_field(s, "cta_clicks"), 0) or 0

            retention = to_float(pick_field(s, "retention_rate", "completion_rate", "view_rate"))
            if retention is None and p_start and p_start > 0 and p_end is not None:
                retention = round(p_end / p_start, 4)

            drop_off = to_float(pick_field(s, "drop_off_rate", "dropoff_rate"))
            if drop_off is None and retention is not None:
                drop_off = round(1.0 - retention, 4)

            cta_per_100 = (
                round((cta_clicks / p_start) * 100.0, 2)
                if p_start and p_start > 0
                else None
            )
            demo = to_bool(pick_field(s, "has_product_demo", "product_demo", "is_demo"), False)
            scene_desc = pick_field(
                s, "scene_description", "segment_label", "scene", "label", default=""
            )
            seg_id = str(pick_field(s, "segment_report_id", "segment_id", default=s.get("_source_rowid")))
            ts_mmss = f"{_fmt_mmss(start_s)}–{_fmt_mmss(end_s)}" if end_s > start_s else None

            parsed_segs.append(
                {
                    "segment_id": seg_id,
                    "delivery_id": pick_field(s, "delivery_id"),
                    "start_sec": round(start_s, 3),
                    "end_sec": round(end_s, 3),
                    "timestamp_range": f"{start_s:.1f}s-{end_s:.1f}s" if end_s else None,
                    "timestamp_mmss": ts_mmss,
                    "scene_description": scene_desc,
                    "playbacks_at_start": p_start,
                    "playbacks_at_end": p_end,
                    "cta_clicks": cta_clicks,
                    "cta_clicks_per_100": cta_per_100,
                    "retention_rate": retention,
                    "drop_off_rate": drop_off,
                    "has_product_demo": demo,
                    "views": p_start,
                }
            )
            evidence_refs.append(
                EvidenceRef(
                    source_id=seg_id,
                    detail=f"Video segment {ts_mmss or ''} ({ad_id}): {cta_clicks} CTA clicks across {p_start} starts ({cta_per_100} per 100).",
                    source_db=str(s.get("_source_db", "video_segment_metrics.sqlite")),
                    source_table=str(s.get("_source_table", "video_segment_metrics")),
                    record_id=seg_id,
                    case_id=str(case_id),
                    campaign_id=data.get("campaign_id"),
                    ad_id=ad_id,
                    creative_id=creative_id,
                    delivery_id=str(pick_field(s, "delivery_id", default="")),
                    summary=f"Segment {ts_mmss}: retention={retention}, cta_clicks={cta_clicks}/{p_start}",
                )
            )
        parsed_segs.sort(key=lambda x: (x["start_sec"] or 0.0))

        evidence_refs.append(
            EvidenceRef(
                source_id=ad_id,
                detail=f"Ad {ad_id}: copy='{(body_copy or headline)[:80]}', cta='{cta}'",
                source_db=str(ad.get("_source_db", "ads.sqlite")),
                source_table=str(ad.get("_source_table", "ads")),
                record_id=ad_id,
                case_id=str(case_id),
                campaign_id=data.get("campaign_id"),
                ad_id=ad_id,
                creative_id=creative_id,
                summary=f"Creative {creative_id} (ad={ad_id}, cta='{cta}', media_on_disk={media_available})",
            )
        )

        inspected_ads.append(
            {
                "ad_id": ad_id,
                "creative_id": creative_id,
                "brand": pick_field(ad, "brand", default=""),
                "ad_source": pick_field(ad, "ad_source", default="campaign"),
                "creative_version": creative_version,
                "asset_type": asset_type,
                "headline": headline,
                "body_copy": body_copy,
                "offer": offer,
                "claims": claims,
                "cta": cta,
                "ad_copy_language": copy_lang,
                "audience_language": audience_lang,
                "visual_notes": visual_notes,
                "raw_media_path": raw_media_path,
                "media_available_on_disk": media_available,
                "media_relative_path": media_rel_path,
                "media_inspection": media_inspection,
                "video_segments": parsed_segs,
            }
        )

    if not client_ads:
        warnings.append(f"No client ads retrieved from ads.sqlite for case_id={case_id}.")

    peer_summary = [
        {
            "ad_id": str(pick_field(p, "ad_id", default="peer")),
            "creative_id": str(pick_field(p, "creative_id", default=pick_field(p, "ad_id", default="peer"))),
            "brand": pick_field(p, "brand", default=""),
            "headline": pick_field(p, "headline", "title", default=""),
            "body_copy": pick_field(p, "ad_copy", "body_copy", default=""),
            "cta": pick_field(p, "cta", "call_to_action", default=""),
            "offer": pick_field(p, "offer", "promotion", default=""),
            "language": pick_field(p, "ad_copy_language", "language", default=""),
            "is_peer": True,
        }
        for p in peer_ads[:10]
    ]

    return {
        "case_id": str(case_id),
        "creatives": inspected_ads,
        "peer_creatives_inspiration": peer_summary,
        "inspection_warnings": warnings,
        "evidence_refs": evidence_refs,
    }
