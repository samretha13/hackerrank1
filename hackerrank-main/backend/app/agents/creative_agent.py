"""Agents 3 & 6: Creative Intelligence and Creative Recommendation nodes."""

from __future__ import annotations

from typing import Any

from app.database.repositories import ChallengeRepository
from app.models.decision_models import CreativeBrief, CreativeRecommendationItem
from app.services.llm_service import LLMService
from app.tools.creative_tools import inspect_creative_assets


def run_creative_intelligence_node(
    state: dict[str, Any], repo: ChallengeRepository
) -> dict[str, Any]:
    """Agent 3: Inspect creative copy, real media files, and video segment timestamps."""
    case_id = str(state["case_id"])
    bundle = state["bundle"]
    creative_data = inspect_creative_assets(repo, case_id, bundle=bundle)

    audit_steps = list(state.get("audit_steps", []))
    audit_steps.append(
        {
            "agent": "Agent 3: Creative Intelligence",
            "status": "completed",
            "summary": (
                f"Inspected {len(creative_data.get('creatives', []))} client creatives, "
                f"{sum(1 for c in creative_data.get('creatives', []) if c.get('media_available_on_disk'))} "
                f"media assets verified on disk, {len(creative_data.get('inspection_warnings', []))} warnings."
            ),
        }
    )
    return {
        "creative_data": creative_data,
        "audit_steps": audit_steps,
    }


def run_creative_recommendation_node(
    state: dict[str, Any], llm_service: LLMService | None = None
) -> dict[str, Any]:
    """Agent 6: Generate evidence-grounded creative recommendations matching output_json.md."""
    client_ctx = state["client_context"]
    creative_data = state["creative_data"]
    delivery_dims = state["delivery_dims"]
    opt_result = state["optimization_result"]
    directives = client_ctx.get("directives") or {}
    asks_creative_or_test = bool(directives.get("asks_for_test_or_creative", False))

    prot_name = client_ctx.get("protected_metric_name") or "protected_metric"
    prot_limit = client_ctx.get("protected_metric_limit")
    qual_outcome = client_ctx.get("qualifying_outcome") or "qualifying outcomes"

    pairs_by_ad: dict[str, list[dict[str, Any]]] = {}
    for p in delivery_dims.get("enriched_pairs", []):
        pairs_by_ad.setdefault(p["ad_id"], []).append(p)

    allocated_ad_ids = {a.ad_id for a in opt_result.get("allocations", [])}
    recs: list[CreativeRecommendationItem] = []

    for c in creative_data.get("creatives", []):
        ad_id = c["ad_id"]
        creative_id = c["creative_id"]
        ad_pairs = pairs_by_ad.get(ad_id, [])
        tot_outcomes = sum(p.get("qualifying_outcomes", 0) for p in ad_pairs)
        tot_spend = sum(p.get("spend_usd", 0.0) for p in ad_pairs)
        cpo = round(tot_spend / tot_outcomes, 2) if tot_outcomes > 0 else None
        breach = any(p.get("protected_metric_compliant") is False for p in ad_pairs)
        copy_lang = c.get("ad_copy_language")
        mismatched_lang_pair = next(
            (
                p
                for p in ad_pairs
                if copy_lang
                and p.get("audience_language")
                and str(p["audience_language"]).lower() != "unknown"
                and str(copy_lang).lower() != "unknown"
                and str(copy_lang).split("-")[0].lower() != str(p["audience_language"]).split("-")[0].lower()
            ),
            None,
        )
        segs = c.get("video_segments", [])
        late_demo_seg = next(
            (s for s in segs if s.get("has_product_demo") and (s.get("start_sec") or 0) >= 3.0),
            None,
        )
        high_cta_late_seg = max(
            (s for s in segs if (s.get("start_sec") or 0) >= 3.0 and (s.get("cta_clicks_per_100") or 0) > 1.5),
            key=lambda s: s.get("cta_clicks_per_100") or 0.0,
            default=None,
        )
        early_dropoff_seg = next(
            (s for s in segs if (s.get("drop_off_rate") or 0) >= 0.35),
            None,
        )

        refs = [f"ads.sqlite:ad_id={ad_id},creative_id={creative_id}"]
        if c.get("media_available_on_disk") and c.get("media_relative_path"):
            refs.append(f"media:{c['media_relative_path']}")

        evidence_notes: list[str] = []
        if tot_outcomes > 0:
            evidence_notes.append(
                f"Pre-cutoff performance: {tot_outcomes} {qual_outcome} on ${tot_spend:,.2f} spend (CPO=${cpo})."
            )
        if c.get("body_copy") or c.get("headline"):
            evidence_notes.append(f"Copy: \"{(c.get('body_copy') or c.get('headline'))[:120]}\"")
        if c.get("cta"):
            evidence_notes.append(f"Current CTA: \"{c['cta']}\"")
        if late_demo_seg:
            ts = late_demo_seg.get("timestamp_range") or f"{late_demo_seg.get('start_sec')}s"
            refs.append(f"video_segment_metrics:{ad_id}@{ts}")
            evidence_notes.append(
                f"Product demo appears at {ts} ({late_demo_seg.get('scene_description')})."
            )
        if high_cta_late_seg:
            ts_mm = high_cta_late_seg.get("timestamp_mmss") or high_cta_late_seg.get("timestamp_range")
            refs.append(f"video_segment_metrics:{ad_id}@{ts_mm}")
            evidence_notes.append(
                f"Later segment {ts_mm} drew {high_cta_late_seg.get('cta_clicks')} CTA clicks across "
                f"{high_cta_late_seg.get('playbacks_at_start')} starts ({high_cta_late_seg.get('cta_clicks_per_100')} per 100)."
            )
        if early_dropoff_seg:
            ts_drop = early_dropoff_seg.get("timestamp_range") or f"{early_dropoff_seg.get('start_sec')}s"
            refs.append(f"video_segment_metrics:{ad_id}@{ts_drop}")
            evidence_notes.append(
                f"High segment drop-off ({early_dropoff_seg.get('drop_off_rate')}) observed at {ts_drop}."
            )

        # Only emit recommendations when there is an actionable creative issue, video hook finding, language mismatch, or explicit prompt
        if breach and (asks_creative_or_test or ad_id in allocated_ad_ids or len(creative_data.get("creatives", [])) <= 3):
            action = "pause"
            element = "offer & expectation copy"
            what_to_keep = f"Headline '{c['headline']}'" if c.get("headline") else "Core product identifier"
            what_to_change = (
                f"Pause rollout and revise expectation-setting claims to eliminate "
                f"{prot_name} breach (limit {prot_limit})."
            )
            why = f"Observed {prot_name} failed limit ({prot_limit}); scaling without creative adjustment breaches client guardrail."
            expected_imp = f"Bring {prot_name} within limit ({prot_limit}) before re-allocating spend."
            reference = (c.get("body_copy") or c.get("headline") or None)
            source_id = ad_id
            brief = CreativeBrief(
                scene="Clear product capability walkthrough showing exact specifications and eligibility terms",
                message=f"Set transparent expectations to reduce post-conversion {prot_name}.",
                headline=f"{c.get('headline') or 'Verified Quality'} — Clear Specs & Fit",
                cta=c.get("cta") or "See Full Details",
                language=str(copy_lang or "en"),
            )
        elif mismatched_lang_pair:
            target_lang = mismatched_lang_pair["audience_language"]
            action = "test_new"
            element = "ad copy language"
            what_to_keep = f"Core value proposition and offer ('{c.get('offer') or c.get('headline') or 'current offer'}')"
            what_to_change = (
                f"Localize ad copy from '{copy_lang}' to '{target_lang}' matching "
                f"scope {mismatched_lang_pair['scope_id']} audience language."
            )
            why = f"Ad copy language ({copy_lang}) differs from audience language ({target_lang})."
            expected_imp = f"Lower cost per {qual_outcome} in {mismatched_lang_pair.get('market')}."
            reference = f"copy={copy_lang} vs audience={target_lang}"
            source_id = ad_id
            brief = CreativeBrief(
                scene=f"Culturally localized opening tailored to {mismatched_lang_pair.get('market')} audience",
                message=f"Localized adaptation of '{c.get('body_copy') or c.get('headline') or 'primary value prop'}' in {target_lang}.",
                headline=f"[{target_lang} localization] {c.get('headline') or 'Primary Product Benefit'}",
                cta=f"[{target_lang}] {c.get('cta') or 'Get Started'}",
                language=str(target_lang),
            )
        elif high_cta_late_seg or late_demo_seg or early_dropoff_seg:
            seg_focus = high_cta_late_seg or late_demo_seg or early_dropoff_seg
            ts_ref = seg_focus.get("timestamp_mmss") or seg_focus.get("timestamp_range")
            action = "modify"
            element = "video opening"
            what_to_keep = f"Retain high-engagement segment ({ts_ref}) and CTA ('{c.get('cta') or 'primary CTA'}')."
            what_to_change = f"Open the video with the {ts_ref} segment first instead of burying it later in the cut."
            why = (
                f"Segment {ts_ref} generated {seg_focus.get('cta_clicks_per_100')} CTA clicks/100 starts "
                if high_cta_late_seg
                else "Video segment telemetry shows early viewer drop-off before the product demo appears."
            )
            expected_imp = f"Higher opening retention and improved click-to-{qual_outcome} conversion."
            reference = ts_ref
            source_id = str(seg_focus.get("segment_id") or ad_id)
            brief = CreativeBrief(
                scene=f"Open immediately (00:00–00:03) with the {ts_ref} scene",
                message="Lead immediately with tangible product outcome before secondary details.",
                headline=c.get("headline") or "See It Work in Seconds",
                cta=c.get("cta") or "Try Now",
                language=str(copy_lang or "en"),
                opening_hook=f"Move {ts_ref} scene to 00:00 opening",
            )
        elif asks_creative_or_test and ad_id in allocated_ad_ids:
            action = "test_new"
            element = "primary copy"
            copy_snippet = str(c.get("body_copy") or c.get("headline") or "").strip()
            what_to_keep = f"Retain visual asset, offer, and CTA ('{c.get('cta') or 'current CTA'}')."
            what_to_change = (
                f"Test an explicit qualifying-step instruction variant of '{ad_id}' against the baseline copy."
            )
            why = "Controlled single-variable copy test requested while keeping winning visual and audience fixed."
            expected_imp = f"Lower cost per {qual_outcome} while holding {prot_name} compliant."
            reference = copy_snippet[:140] if copy_snippet else None
            source_id = ad_id
            brief = CreativeBrief(
                scene="Existing winning creative visual with updated copy instruction",
                message="State explicit qualifying action clearly in copy.",
                headline=c.get("headline") or copy_snippet[:60],
                cta=c.get("cta") or "Learn More",
                language=str(copy_lang or "en"),
            )
        else:
            # Skip noisy creative recommendations when no creative issue or test request exists
            continue

        mi = c.get("media_inspection", {})
        if mi.get("media_available_on_disk") and mi.get("asset_kind") == "image":
            evidence_notes.append(
                f"Disk image verified: {mi.get('width_px')}x{mi.get('height_px')} {mi.get('format')}, "
                f"mean_luminance={mi.get('mean_luminance_0_255')}."
            )

        recs.append(
            CreativeRecommendationItem(
                ad_id=ad_id,
                ad_variant_id=ad_id,
                creative_id=creative_id,
                element=element,
                proposed_change=what_to_change,
                reference=reference,
                source_id=source_id,
                action=action,
                what_to_keep=what_to_keep,
                what_to_change=what_to_change,
                why=why,
                supporting_evidence=evidence_notes or ["Grounded in ads.sqlite metadata."],
                creative_refs=refs,
                expected_primary_metric_improvement=expected_imp,
                protected_metric_to_monitor=f"{prot_name} (limit: {prot_limit})",
                creative_brief=brief,
            )
        )

    if llm_service is not None:
        _, _ = llm_service.get_active_info()

    audit_steps = list(state.get("audit_steps", []))
    audit_steps.append(
        {
            "agent": "Agent 6: Creative Recommendation",
            "status": "completed",
            "summary": f"Generated {len(recs)} evidence-backed creative recommendations.",
        }
    )
    return {
        "creative_recommendations": recs,
        "audit_steps": audit_steps,
    }
