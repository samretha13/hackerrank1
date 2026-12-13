"""Schema-aware repository layer enforcing joins, client isolation, and as_of cutoffs."""

from __future__ import annotations

import csv
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from app.database.connections import SQLiteInspector


def pick_field(record: dict[str, Any], *aliases: str, default: Any = None) -> Any:
    """Case-insensitive field lookup across candidate column aliases."""
    if not record:
        return default
    lower_map = {str(k).lower(): v for k, v in record.items()}
    for alias in aliases:
        key = alias.lower()
        if key in lower_map:
            val = lower_map[key]
            if val is not None and str(val).strip() != "":
                return val
    return default


def to_float(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("$", "").replace("%", "")
    if not text:
        return default
    try:
        return float(text)
    except ValueError:
        return default


def to_int(value: Any, default: int | None = None) -> int | None:
    val = to_float(value)
    return int(round(val)) if val is not None else default


def to_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "eligible", "active", "allowed", "pass"}:
        return True
    if text in {"0", "false", "no", "n", "ineligible", "inactive", "blocked", "denied"}:
        return False
    return default


def parse_date_safe(value: Any) -> date | None:
    """Parse ISO or common date/datetime strings into a calendar date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    iso_match = re.match(r"^(\d{4}-\d{2}-\d{2})", raw)
    if iso_match:
        try:
            return datetime.strptime(iso_match.group(1), "%Y-%m-%d").date()
        except ValueError:
            pass
    for fmt in ("%Y/%m/%d", "%d-%m-%Y", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def extract_record_date(record: dict[str, Any]) -> tuple[date | None, str | None]:
    """Identify the report/publication/cutoff-relevant date on a record (excluding settles_on!)."""
    for field_name in (
        "reported_on",
        "published_at",
        "published_date",
        "report_published_at",
        "report_date",
        "reported_at",
        "available_at",
        "effective_on",
        "as_of",
        "as_of_date",
        "window_end",
        "end_date",
        "test_end_date",
        "delivery_end_date",
        "delivery_date",
        "date",
        "created_at",
    ):
        raw_val = pick_field(record, field_name)
        parsed = parse_date_safe(raw_val)
        if parsed is not None:
            return parsed, str(raw_val)
    return None, None


def partition_by_cutoff(
    records: list[dict[str, Any]], as_of_date: date | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split records into (eligible <= as_of, post_cutoff > as_of)."""
    if as_of_date is None:
        return list(records), []
    eligible: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for rec in records:
        rec_date, raw_date = extract_record_date(rec)
        eff_date = parse_date_safe(pick_field(rec, "effective_on"))
        is_post = (rec_date is not None and rec_date > as_of_date) or (
            eff_date is not None and eff_date > as_of_date
        )
        if is_post:
            excluded_rec = dict(rec)
            excluded_rec["_cutoff_excluded_reason"] = (
                f"Record date {raw_date or eff_date} is after as_of cutoff {as_of_date.isoformat()}"
            )
            excluded.append(excluded_rec)
        else:
            eligible.append(rec)
    return eligible, excluded


class ChallengeRepository:
    """Data access layer across CSVs, campaign briefs, SQLite DBs, and media."""

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = dataset_dir
        self.inspector = SQLiteInspector(dataset_dir)
        self._brief_cache: dict[str, dict[str, Any]] | None = None
        self._request_cache: dict[str, list[dict[str, Any]]] = {}

    def refresh(self) -> None:
        self._brief_cache = None
        self._request_cache.clear()
        self.inspector.discover_databases()

    # ------------------------------------------------------------------
    # CSV & Output Spec Loaders
    # ------------------------------------------------------------------

    def read_csv_rows(self, filename: str) -> list[dict[str, Any]]:
        path = self.dataset_dir / filename
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            return [dict(row) for row in reader]

    def read_output_header_template(self) -> list[str]:
        path = self.dataset_dir / "output.csv"
        if not path.exists():
            return [
                "case_id",
                "allocations_json",
                "unallocated_budget_usd",
                "decision_metrics_json",
                "creative_recommendations_json",
                "comparisons_json",
                "evidence_refs_json",
                "rationale",
            ]
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header:
                return [col.strip() for col in header]
        return []

    def read_output_json_guide(self) -> str:
        path = self.dataset_dir / "output_json.md"
        if path.exists():
            return path.read_text(encoding="utf-8", errors="replace")
        return ""

    def get_requests(
        self, source: str = "marketing_requests"
    ) -> list[dict[str, Any]]:
        if source in self._request_cache:
            return self._request_cache[source]
        filename = (
            "sample_marketing_requests.csv"
            if source == "sample_marketing_requests"
            else "marketing_requests.csv"
        )
        rows = self.read_csv_rows(filename)
        self._request_cache[source] = rows
        return rows

    def get_request_by_case_id(
        self, case_id: str, source: str | None = None
    ) -> dict[str, Any] | None:
        sources = (
            [source]
            if source
            else ["marketing_requests", "sample_marketing_requests"]
        )
        for src in sources:
            for row in self.get_requests(src):
                cid = pick_field(row, "case_id", "request_id", "id")
                if cid is not None and str(cid) == str(case_id):
                    copy_row = dict(row)
                    copy_row["_request_source"] = src
                    return copy_row
        return None

    # ------------------------------------------------------------------
    # Campaign Briefs
    # ------------------------------------------------------------------

    def load_campaign_briefs(self) -> dict[str, dict[str, Any]]:
        if self._brief_cache is not None:
            return self._brief_cache

        briefs: dict[str, dict[str, Any]] = {}
        briefs_dir = self.dataset_dir / "campaign_briefs"
        if not briefs_dir.exists():
            self._brief_cache = briefs
            return briefs

        for path in sorted(briefs_dir.rglob("*")):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            if ext == ".json":
                try:
                    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                    items = data if isinstance(data, list) else [data]
                    for item in items:
                        if isinstance(item, dict):
                            cid = str(
                                pick_field(item, "campaign_id", "id", default=path.stem)
                            )
                            item["_brief_file"] = str(path.relative_to(self.dataset_dir))
                            briefs[cid] = item
                except json.JSONDecodeError:
                    continue
            elif ext == ".csv":
                with path.open("r", encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        cid = str(
                            pick_field(row, "campaign_id", "id", default=path.stem)
                        )
                        row["_brief_file"] = str(path.relative_to(self.dataset_dir))
                        briefs[cid] = dict(row)
            elif ext in {".md", ".txt", ".yaml", ".yml"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                parsed = self._parse_text_brief(text, path.stem)
                parsed["_brief_file"] = str(path.relative_to(self.dataset_dir)).replace("\\", "/")
                parsed["brand_slug"] = path.stem
                parsed["raw_text"] = text
                cid = str(pick_field(parsed, "campaign_id", default=path.stem))
                briefs[cid] = parsed

        self._brief_cache = briefs
        return briefs

    @staticmethod
    def _parse_text_brief(text: str, stem: str) -> dict[str, Any]:
        """Parse both `key: val` and `- **Key** val` markdown brief formats."""
        parsed: dict[str, Any] = {"campaign_id": stem}
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("# ") and "title" not in parsed:
                parsed["title"] = stripped.lstrip("# ").strip()
                if "·" in parsed["title"]:
                    parsed["client_id"] = parsed["title"].split("·", 1)[0].strip()

            clean = stripped.lstrip("-* ").strip()
            # Match `- **Campaign ID** `campaign_18`` or `- **Primary metric** Cost per...`
            bold_match = re.match(r"^\*\*([^*]+)\*\*\s*(.+)$", clean)
            if bold_match:
                key_raw = bold_match.group(1).rstrip(":").strip()
                val = bold_match.group(2).strip().strip("`").strip()
                key = re.sub(r"[^a-z0-9]+", "_", key_raw.lower()).strip("_")
                if key and val:
                    parsed[key] = val
                    if key == "total_budget":
                        m_num = re.search(r"([0-9]+(?:\.[0-9]+)?)", val.replace(",", ""))
                        if m_num:
                            parsed["budget_usd"] = m_num.group(1)
                continue

            if ":" in clean:
                key_raw, val = clean.split(":", 1)
                key = re.sub(r"[^a-z0-9]+", "_", key_raw.strip().lower()).strip("_")
                value = val.strip().strip("`").strip()
                if key and value:
                    parsed[key] = value
        return parsed

    def get_campaign_brief(self, campaign_id: str | None) -> dict[str, Any] | None:
        if not campaign_id:
            return None
        briefs = self.load_campaign_briefs()
        if str(campaign_id) in briefs:
            return briefs[str(campaign_id)]
        for key, brief in briefs.items():
            if str(pick_field(brief, "campaign_id", default=key)) == str(campaign_id):
                return brief
            if str(campaign_id) in key:
                return brief
        return None

    # ------------------------------------------------------------------
    # Multi-table Introspected SQLite Queries
    # ------------------------------------------------------------------

    def _query_db_multi_table(
        self,
        db_name: str,
        candidate_columns: list[str],
        values: list[Any],
    ) -> list[dict[str, Any]]:
        schema = self.inspector.get_schema(db_name)
        if not schema or not values:
            return []
        matches = schema.tables_with_column(*candidate_columns)
        rows: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, Any]] = set()
        for tbl_name, col_name in matches:
            fetched = self.inspector.query_where_in(db_name, tbl_name, col_name, values)
            for row in fetched:
                dedup = (
                    tbl_name,
                    row.get("_source_rowid") or json.dumps(row, sort_keys=True, default=str),
                )
                if dedup not in seen_keys:
                    seen_keys.add(dedup)
                    rows.append(row)
        return rows

    def _read_all_rows_from_db(
        self, db_name: str, limit: int | None = None
    ) -> list[dict[str, Any]]:
        schema = self.inspector.get_schema(db_name)
        if not schema:
            return []
        rows: list[dict[str, Any]] = []
        for tbl_name in schema.tables:
            rows.extend(self.inspector.query_all(db_name, tbl_name, limit=limit))
        return rows

    def get_case_scopes(self, case_id: str) -> list[dict[str, Any]]:
        return self._query_db_multi_table(
            "case_scopes.sqlite", ["case_id", "request_id"], [case_id]
        )

    def get_peer_scopes(self) -> list[dict[str, Any]]:
        schema = self.inspector.get_schema("case_scopes.sqlite")
        if not schema:
            return []
        all_rows = self._read_all_rows_from_db("case_scopes.sqlite")
        return [
            r
            for r in all_rows
            if pick_field(r, "case_id") is None
            or to_bool(pick_field(r, "is_peer", "is_competitor"), False)
        ]

    def get_deliveries_for_scopes(
        self, scope_ids: list[str], campaign_id: str | None = None
    ) -> list[dict[str, Any]]:
        rows = self._query_db_multi_table(
            "delivery_report.sqlite", ["scope_id"], scope_ids
        )
        if not rows and campaign_id:
            rows = self._query_db_multi_table(
                "delivery_report.sqlite", ["campaign_id"], [campaign_id]
            )
        return rows

    def get_ads_by_ids(
        self, ad_ids: list[str], campaign_id: str | None = None
    ) -> list[dict[str, Any]]:
        rows = self._query_db_multi_table("ads.sqlite", ["ad_id"], ad_ids)
        if campaign_id:
            campaign_ads = self._query_db_multi_table(
                "ads.sqlite", ["campaign_id"], [campaign_id]
            )
            seen = {(r.get("_source_table"), pick_field(r, "ad_id")) for r in rows}
            for item in campaign_ads:
                key = (item.get("_source_table"), pick_field(item, "ad_id"))
                if key not in seen:
                    seen.add(key)
                    rows.append(item)
        return rows

    def get_peer_ads(
        self,
        exclude_client_id: str | None = None,
        exclude_campaign_id: str | None = None,
        objective: str | None = None,
        campaign_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve competitor/peer creatives clearly tagged as peer inspiration only."""
        all_ads = self._read_all_rows_from_db("ads.sqlite")
        peers: list[dict[str, Any]] = []
        for ad in all_ads:
            ad_src = str(pick_field(ad, "ad_source", default="")).lower()
            is_comp = ad_src == "peer" or to_bool(
                pick_field(ad, "is_competitor", "is_peer", "competitor"), False
            )
            camp_id = pick_field(ad, "campaign_id")
            if is_comp and campaign_id and camp_id and str(camp_id) == str(campaign_id):
                tagged = dict(ad)
                tagged["_is_peer"] = True
                peers.append(tagged)
        if peers:
            return peers[:25]
        for ad in all_ads:
            ad_src = str(pick_field(ad, "ad_source", default="")).lower()
            is_comp = ad_src == "peer" or to_bool(
                pick_field(ad, "is_competitor", "is_peer", "competitor"), False
            )
            cid = pick_field(ad, "client_id")
            camp_id = pick_field(ad, "campaign_id")
            if exclude_campaign_id and camp_id and str(camp_id) == str(exclude_campaign_id) and not is_comp:
                continue
            if exclude_client_id and cid and str(cid) == str(exclude_client_id) and not is_comp:
                continue
            if is_comp:
                tagged = dict(ad)
                tagged["_is_peer"] = True
                peers.append(tagged)
        return peers[:25]

    def get_ad_limits(
        self,
        ad_ids: list[str],
        scope_ids: list[str] | None = None,
        campaign_id: str | None = None,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, Any]] = set()
        if scope_ids:
            for r in self._query_db_multi_table("ad_limits.sqlite", ["scope_id"], scope_ids):
                key = (r.get("_source_table", ""), r.get("_source_rowid"))
                if key not in seen:
                    seen.add(key)
                    rows.append(r)
        if ad_ids:
            for r in self._query_db_multi_table("ad_limits.sqlite", ["ad_id"], ad_ids):
                sid = pick_field(r, "scope_id")
                if scope_ids and sid is not None and str(sid) not in set(scope_ids):
                    continue
                key = (r.get("_source_table", ""), r.get("_source_rowid"))
                if key not in seen:
                    seen.add(key)
                    rows.append(r)
        if not rows and campaign_id:
            rows = self._query_db_multi_table(
                "ad_limits.sqlite", ["campaign_id"], [campaign_id]
            )
        return rows

    def get_outcome_reports(self, delivery_ids: list[str]) -> list[dict[str, Any]]:
        return self._query_db_multi_table(
            "outcome_reports.sqlite", ["delivery_id"], delivery_ids
        )

    def get_secondary_reports(self, delivery_ids: list[str]) -> list[dict[str, Any]]:
        return self._query_db_multi_table(
            "secondary_reports.sqlite", ["delivery_id"], delivery_ids
        )

    def get_ab_tests(
        self,
        delivery_ids: list[str],
        ad_ids: list[str],
        scope_ids: list[str],
        campaign_id: str | None = None,
        case_id: str | None = None,
    ) -> list[dict[str, Any]]:
        schema = self.inspector.get_schema("ab_tests.sqlite")
        if not schema:
            return []
        collected: list[dict[str, Any]] = []
        seen: set[tuple[str, Any]] = set()
        comp_ids: set[str] = set()

        for cols, vals in (
            (["delivery_id", "control_delivery_id", "variant_delivery_id", "arm_a_delivery_id", "arm_b_delivery_id"], delivery_ids),
            (["ad_id", "control_ad_id", "variant_ad_id", "arm_a_ad_id", "arm_b_ad_id"], ad_ids),
            (["scope_id"], scope_ids),
            (["case_id"], [case_id] if case_id else []),
            (["campaign_id"], [campaign_id] if campaign_id else []),
        ):
            if not vals:
                continue
            for tbl_name in schema.tables:
                tbl = schema.tables[tbl_name]
                col_map = {c.lower(): c for c in tbl.column_names}
                for col in cols:
                    if col.lower() in col_map:
                        matched = self.inspector.query_where_in(
                            "ab_tests.sqlite", tbl_name, col_map[col.lower()], vals
                        )
                        for row in matched:
                            cid = pick_field(row, "comparison_id", "test_id")
                            if cid:
                                comp_ids.add(str(cid))
                            key = (tbl_name, row.get("_source_rowid"))
                            if key not in seen:
                                seen.add(key)
                                collected.append(row)

        # Fetch all sibling arms sharing the same comparison_id
        if comp_ids:
            for row in self._query_db_multi_table(
                "ab_tests.sqlite", ["comparison_id", "test_id"], list(comp_ids)
            ):
                key = (row.get("_source_table", ""), row.get("_source_rowid"))
                if key not in seen:
                    seen.add(key)
                    collected.append(row)
        return collected

    def get_video_segment_metrics(
        self,
        ad_ids: list[str],
        creative_ids: list[str],
        delivery_ids: list[str],
    ) -> list[dict[str, Any]]:
        schema = self.inspector.get_schema("video_segment_metrics.sqlite")
        if not schema:
            return []
        collected: list[dict[str, Any]] = []
        seen: set[tuple[str, Any]] = set()
        for cols, vals in (
            (["delivery_id"], delivery_ids),
            (["ad_id"], ad_ids),
            (["creative_id"], creative_ids),
        ):
            if not vals:
                continue
            for row in self._query_db_multi_table(
                "video_segment_metrics.sqlite", cols, vals
            ):
                key = (row.get("_source_table", ""), row.get("_source_rowid"))
                if key not in seen:
                    seen.add(key)
                    collected.append(row)
        return collected

    def resolve_media_path(self, raw_media_path: str | None) -> Path | None:
        """Resolve an existing media file safely under dataset_dir/media or dataset_dir."""
        if not raw_media_path:
            return None
        cleaned = str(raw_media_path).strip().lstrip("/\\")
        candidates = [
            self.dataset_dir / cleaned,
            self.dataset_dir / "media" / cleaned,
            self.dataset_dir / "media" / Path(cleaned).name,
        ]
        dataset_resolved = self.dataset_dir.resolve()
        for cand in candidates:
            try:
                resolved = cand.resolve()
            except OSError:
                continue
            if resolved.is_file() and str(resolved).startswith(str(dataset_resolved)):
                return resolved
        return None

    # ------------------------------------------------------------------
    # Full Case Context Assembly (Enforcing Joins & Cutoff)
    # ------------------------------------------------------------------

    def get_case_bundle(
        self, case_id: str, source: str | None = None
    ) -> dict[str, Any]:
        """Retrieve complete evidence bundle for a case_id with strict cutoff filtering."""
        request = self.get_request_by_case_id(case_id, source=source)
        scopes_raw = self.get_case_scopes(case_id)

        campaign_id = pick_field(request or {}, "campaign_id")
        if not campaign_id and scopes_raw:
            campaign_id = pick_field(scopes_raw[0], "campaign_id")
        campaign_id_str = str(campaign_id) if campaign_id is not None else None

        brief = self.get_campaign_brief(campaign_id_str)
        client_id = (
            pick_field(request or {}, "client_id")
            or pick_field(brief or {}, "client_id", "brand_slug")
        )
        if not client_id and scopes_raw:
            client_id = pick_field(scopes_raw[0], "client_id")
        client_id_str = str(client_id) if client_id is not None else None

        as_of_raw = pick_field(request or {}, "as_of", "as_of_date", "cutoff_date")
        as_of_date = parse_date_safe(as_of_raw)

        # Partition scopes into client scopes vs peer scopes
        client_scopes: list[dict[str, Any]] = []
        peer_scopes: list[dict[str, Any]] = []
        for s in scopes_raw:
            scope_type = str(
                pick_field(s, "scope_type", "entity_type", default="client")
            ).lower()
            is_peer = to_bool(pick_field(s, "is_peer", "is_competitor"), False) or (
                scope_type in {"peer", "competitor", "benchmark"}
            )
            if is_peer:
                peer_scopes.append(s)
            else:
                client_scopes.append(s)

        client_scope_ids = [
            str(pick_field(s, "scope_id"))
            for s in client_scopes
            if pick_field(s, "scope_id") is not None
        ]

        # Retrieve deliveries strictly for client scopes
        deliveries_raw = self.get_deliveries_for_scopes(
            client_scope_ids, campaign_id=campaign_id_str
        )
        if client_scope_ids:
            deliveries_raw = [
                d
                for d in deliveries_raw
                if pick_field(d, "scope_id") is None
                or str(pick_field(d, "scope_id")) in set(client_scope_ids)
            ]

        deliveries, deliveries_post_cutoff = partition_by_cutoff(
            deliveries_raw, as_of_date
        )

        delivery_ids = [
            str(pick_field(d, "delivery_id", "id"))
            for d in deliveries
            if pick_field(d, "delivery_id", "id") is not None
        ]
        ad_ids = sorted(
            {
                str(pick_field(d, "ad_id"))
                for d in deliveries
                if pick_field(d, "ad_id") is not None
            }
            | {
                str(pick_field(s, "ad_id"))
                for s in client_scopes
                if pick_field(s, "ad_id") is not None
            }
        )

        # Outcome and secondary reports joined by delivery_id & filtered by reported_on <= as_of
        outcomes_raw = self.get_outcome_reports(delivery_ids)
        outcomes, outcomes_post_cutoff = partition_by_cutoff(outcomes_raw, as_of_date)

        secondary_raw = self.get_secondary_reports(delivery_ids)
        secondary_reports, secondary_post_cutoff = partition_by_cutoff(
            secondary_raw, as_of_date
        )

        ads_all = self.get_ads_by_ids(ad_ids, campaign_id=campaign_id_str)
        client_ads: list[dict[str, Any]] = []
        competitor_ads: list[dict[str, Any]] = []
        for ad in ads_all:
            ad_src = str(pick_field(ad, "ad_source", default="")).lower()
            is_comp = (
                ad_src == "peer"
                or to_bool(pick_field(ad, "is_competitor", "is_peer", "competitor"), False)
            )
            ad_client = pick_field(ad, "client_id")
            if is_comp or (client_id_str and ad_client and str(ad_client) != client_id_str):
                competitor_ads.append(ad)
            else:
                client_ads.append(ad)

        if not client_id_str and client_ads:
            brand = pick_field(client_ads[0], "brand")
            if brand:
                client_id_str = str(brand)

        creative_ids = sorted(
            {
                str(pick_field(a, "creative_id", default=pick_field(a, "ad_id")))
                for a in client_ads
                if pick_field(a, "creative_id", default=pick_field(a, "ad_id")) is not None
            }
        )
        ad_limits_raw = self.get_ad_limits(
            [str(pick_field(a, "ad_id")) for a in client_ads if pick_field(a, "ad_id")]
            or ad_ids,
            scope_ids=client_scope_ids,
            campaign_id=campaign_id_str,
        )
        ad_limits, ad_limits_post_cutoff = partition_by_cutoff(ad_limits_raw, as_of_date)

        ab_tests_raw = self.get_ab_tests(
            delivery_ids=delivery_ids,
            ad_ids=ad_ids,
            scope_ids=client_scope_ids,
            campaign_id=campaign_id_str,
            case_id=case_id,
        )
        ab_tests, ab_tests_post_cutoff = partition_by_cutoff(ab_tests_raw, as_of_date)

        # Fetch all delivery/outcome/secondary rows referenced by any A/B test arm
        ab_deliv_ids = [
            str(pick_field(t, "delivery_id", "control_delivery_id", "variant_delivery_id", "arm_a_delivery_id", "arm_b_delivery_id"))
            for t in ab_tests
            if pick_field(t, "delivery_id", "control_delivery_id", "variant_delivery_id", "arm_a_delivery_id", "arm_b_delivery_id")
        ]
        missing_ab_delivs = [d for d in set(ab_deliv_ids) if d not in set(delivery_ids)]
        ab_extra_deliveries: list[dict[str, Any]] = []
        ab_extra_outcomes: list[dict[str, Any]] = []
        ab_extra_secondary: list[dict[str, Any]] = []
        if missing_ab_delivs:
            ab_extra_deliveries, _ = partition_by_cutoff(
                self._query_db_multi_table("delivery_report.sqlite", ["delivery_id"], missing_ab_delivs),
                as_of_date,
            )
            ab_extra_outcomes, _ = partition_by_cutoff(
                self.get_outcome_reports(missing_ab_delivs), as_of_date
            )
            ab_extra_secondary, _ = partition_by_cutoff(
                self.get_secondary_reports(missing_ab_delivs), as_of_date
            )

        video_segments_raw = self.get_video_segment_metrics(
            ad_ids=ad_ids, creative_ids=creative_ids, delivery_ids=delivery_ids
        )
        video_segments, video_post_cutoff = partition_by_cutoff(
            video_segments_raw, as_of_date
        )

        # Resolve brief/objective metadata
        primary_objective = str(
            pick_field(request or {}, "objective", "primary_objective")
            or pick_field(brief or {}, "primary_metric", "primary_objective", "objective", default="")
        )
        qualifying_outcome = str(
            pick_field(request or {}, "success_event", "qualifying_outcome", "target_outcome")
            or pick_field(brief or {}, "qualifying_outcome", "target_outcome", default="")
        )
        budget_usd = to_float(
            pick_field(
                request or {},
                "budget_usd",
                "client_budget_usd",
                "budget",
                "total_budget_usd",
            )
            or pick_field(
                brief or {},
                "budget_usd",
                "client_budget_usd",
                "budget",
                "total_budget_usd",
            ),
            default=0.0,
        )
        protected_metric_name = str(
            pick_field(
                request or {},
                "secondary_metric",
                "protected_metric",
                "guardrail_metric",
            )
            or pick_field(
                brief or {},
                "secondary_metric",
                "protected_metric",
                "guardrail_metric",
                default="",
            )
        )
        protected_metric_operator = str(
            pick_field(request or {}, "secondary_operator", default="<=")
        )
        protected_metric_limit = to_float(
            pick_field(
                request or {},
                "secondary_limit_pct",
                "protected_metric_limit",
                "secondary_limit",
                "max_allowed_limit",
                "max_limit",
                "limit",
            )
            or pick_field(
                brief or {},
                "secondary_limit_pct",
                "protected_metric_limit",
                "secondary_limit",
                "max_allowed_limit",
                "max_limit",
                "limit",
            ),
            default=None,
        )
        deadline = str(
            pick_field(request or {}, "decision_deadline", "deadline", "campaign_deadline")
            or pick_field(brief or {}, "decision_deadline", "deadline", "campaign_deadline", default="")
        )
        question = str(pick_field(request or {}, "question", default=""))
        outcome_value_usd = to_float(pick_field(request or {}, "outcome_value_usd"))
        incentive_cost_usd = to_float(pick_field(request or {}, "incentive_cost_usd"), default=0.0)

        post_cutoff_excluded = (
            deliveries_post_cutoff
            + outcomes_post_cutoff
            + secondary_post_cutoff
            + ad_limits_post_cutoff
            + ab_tests_post_cutoff
            + video_post_cutoff
        )

        return {
            "case_id": str(case_id),
            "found": request is not None or bool(scopes_raw),
            "request": request,
            "question": question,
            "brief": brief,
            "client_id": client_id_str,
            "campaign_id": campaign_id_str,
            "as_of": as_of_date.isoformat() if as_of_date else (str(as_of_raw) if as_of_raw else None),
            "as_of_date": as_of_date,
            "decision_deadline": deadline,
            "deadline": deadline,
            "primary_objective": primary_objective,
            "qualifying_outcome": qualifying_outcome,
            "outcome_value_usd": outcome_value_usd,
            "incentive_cost_usd": incentive_cost_usd or 0.0,
            "budget_usd": budget_usd or 0.0,
            "protected_metric_name": protected_metric_name,
            "protected_metric_operator": protected_metric_operator,
            "protected_metric_limit": protected_metric_limit,
            "client_scopes": client_scopes,
            "peer_scopes": peer_scopes,
            "deliveries": deliveries,
            "outcome_reports": outcomes,
            "secondary_reports": secondary_reports,
            "ab_extra_deliveries": ab_extra_deliveries,
            "ab_extra_outcomes": ab_extra_outcomes,
            "ab_extra_secondary": ab_extra_secondary,
            "client_ads": client_ads,
            "competitor_ads": competitor_ads or self.get_peer_ads(
                exclude_client_id=client_id_str,
                exclude_campaign_id=campaign_id_str,
                objective=primary_objective,
                campaign_id=campaign_id_str,
            ),
            "peer_deliveries": [],
            "ad_limits": ad_limits,
            "ab_tests": ab_tests,
            "video_segment_metrics": video_segments,
            "post_cutoff_excluded": post_cutoff_excluded,
        }

    # ------------------------------------------------------------------
    # Aggregation helpers for UI Dashboard & Explorer endpoints
    # ------------------------------------------------------------------

    def list_all_clients_and_campaigns(self) -> dict[str, Any]:
        requests = self.get_requests("marketing_requests") or self.get_requests(
            "sample_marketing_requests"
        )
        briefs = self.load_campaign_briefs()
        scopes = self._read_all_rows_from_db("case_scopes.sqlite")
        ads = self._read_all_rows_from_db("ads.sqlite")
        deliveries = self._read_all_rows_from_db("delivery_report.sqlite")
        outcomes = self._read_all_rows_from_db("outcome_reports.sqlite")
        secondary = self._read_all_rows_from_db("secondary_reports.sqlite")
        ab_tests = self._read_all_rows_from_db("ab_tests.sqlite")
        return {
            "requests": requests,
            "briefs": briefs,
            "scopes": scopes,
            "ads": ads,
            "deliveries": deliveries,
            "outcomes": outcomes,
            "secondary": secondary,
            "ab_tests": ab_tests,
        }
