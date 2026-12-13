"""Isolated synthetic dataset fixture builder strictly for unit/integration tests.

NEVER writes into dataset/ or outputs/. Always writes into pytest tmp_path.
"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from PIL import Image, ImageDraw


def create_synthetic_challenge_fixture(root: Path) -> Path:
    """Create a realistic multi-table SQLite + CSV + brief + media test dataset in tmp_path."""
    ds = root / "test_dataset"
    ds.mkdir(parents=True, exist_ok=True)
    briefs_dir = ds / "campaign_briefs"
    briefs_dir.mkdir(exist_ok=True)
    media_dir = ds / "media"
    media_dir.mkdir(exist_ok=True)

    # Create a real image asset on disk for image inspection tests
    img_path = media_dir / "ad_101_hero.png"
    img = Image.new("RGB", (640, 360), color=(24, 52, 96))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 260, 260], fill=(240, 244, 248))
    img.save(img_path)

    # 1. output.csv header template & output_json.md
    with (ds / "output.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "case_id",
                "allocations_json",
                "unallocated_budget_usd",
                "decision_metrics_json",
                "creative_recommendations_json",
                "comparisons_json",
                "evidence_refs_json",
                "rationale",
            ]
        )
    (ds / "output_json.md").write_text(
        "# Output JSON Guide\nColumns use JSON arrays of objects.\n",
        encoding="utf-8",
    )

    # 2. marketing_requests.csv & sample_marketing_requests.csv
    req_fields = [
        "case_id",
        "client_id",
        "campaign_id",
        "as_of",
        "budget_usd",
        "primary_objective",
        "qualifying_outcome",
        "protected_metric",
        "protected_metric_limit",
    ]
    rows = [
        {
            "case_id": "CASE_RETAIL_01",
            "client_id": "CLIENT_A",
            "campaign_id": "CAMP_RETAIL_1",
            "as_of": "2026-10-15",
            "budget_usd": "5000.00",
            "primary_objective": "Reduce cost per fulfilled order while keeping return rate <= 8%",
            "qualifying_outcome": "fulfilled_orders",
            "protected_metric": "return_rate",
            "protected_metric_limit": "0.08",
        },
        {
            "case_id": "CASE_EMPTY_02",
            "client_id": "CLIENT_B",
            "campaign_id": "CAMP_SW_2",
            "as_of": "2026-10-15",
            "budget_usd": "3000.00",
            "primary_objective": "Maximize qualified downloads within cost per download <= $12",
            "qualifying_outcome": "qualified_downloads",
            "protected_metric": "cost_per_download",
            "protected_metric_limit": "12.0",
        },
    ]
    for fn in ("marketing_requests.csv", "sample_marketing_requests.csv"):
        with (ds / fn).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=req_fields)
            writer.writeheader()
            writer.writerows(rows)

    # 3. campaign_briefs/
    (briefs_dir / "CAMP_RETAIL_1.md").write_text(
        "\n".join(
            [
                "campaign_id: CAMP_RETAIL_1",
                "client_id: CLIENT_A",
                "primary_objective: Reduce cost per fulfilled order while keeping return rate <= 8%",
                "qualifying_outcome: fulfilled_orders",
                "budget_usd: 5000",
                "protected_metric: return_rate",
                "protected_metric_limit: 0.08",
                "deadline: 2026-11-30",
            ]
        ),
        encoding="utf-8",
    )
    (briefs_dir / "CAMP_SW_2.md").write_text(
        "\n".join(
            [
                "campaign_id: CAMP_SW_2",
                "client_id: CLIENT_B",
                "primary_objective: Maximize qualified downloads within cost per download <= $12",
                "qualifying_outcome: qualified_downloads",
                "budget_usd: 3000",
                "protected_metric: cost_per_download",
                "protected_metric_limit: 12.0",
                "deadline: 2026-11-15",
            ]
        ),
        encoding="utf-8",
    )

    # 4. case_scopes.sqlite (with 2 tables to test multi-table discovery!)
    with sqlite3.connect(ds / "case_scopes.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE client_scopes (
                scope_id TEXT PRIMARY KEY,
                case_id TEXT,
                client_id TEXT,
                campaign_id TEXT,
                market TEXT,
                audience TEXT,
                audience_language TEXT,
                placement TEXT,
                eligible INTEGER,
                ineligible_reason TEXT,
                spend_limit_usd REAL,
                arm_a_cost_usd REAL,
                arm_b_cost_usd REAL,
                one_time_fee_usd REAL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE peer_scopes (
                scope_id TEXT PRIMARY KEY,
                case_id TEXT,
                is_peer INTEGER,
                market TEXT,
                placement TEXT
            )
            """
        )
        conn.executemany(
            "INSERT INTO client_scopes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("SC_101", "CASE_RETAIL_01", "CLIENT_A", "CAMP_RETAIL_1", "US", "HighIntent", "en", "feed", 1, "", 2500.0, 200.0, 200.0, 50.0),
                ("SC_102", "CASE_RETAIL_01", "CLIENT_A", "CAMP_RETAIL_1", "DE", "HighIntent", "de", "stories", 1, "", 1500.0, 150.0, 150.0, 0.0),
                ("SC_103", "CASE_RETAIL_01", "CLIENT_A", "CAMP_RETAIL_1", "UK", "Broad", "en", "search", 0, "Regulatory restriction", 1000.0, None, None, 0.0),
                ("SC_201", "CASE_EMPTY_02", "CLIENT_B", "CAMP_SW_2", "US", "Developers", "en", "search", 1, "", 2000.0, 100.0, 100.0, 25.0),
            ],
        )
        conn.execute(
            "INSERT INTO peer_scopes VALUES ('PEER_1', 'CASE_RETAIL_01', 1, 'US', 'feed')"
        )

    # 5. ads.sqlite (client + competitor ads)
    with sqlite3.connect(ds / "ads.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE ad_catalog (
                ad_id TEXT PRIMARY KEY,
                creative_id TEXT,
                client_id TEXT,
                campaign_id TEXT,
                creative_version TEXT,
                asset_type TEXT,
                headline TEXT,
                body_copy TEXT,
                offer TEXT,
                cta TEXT,
                ad_copy_language TEXT,
                media_path TEXT,
                is_competitor INTEGER
            )
            """
        )
        conn.executemany(
            "INSERT INTO ad_catalog VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("AD_101", "CR_101", "CLIENT_A", "CAMP_RETAIL_1", "v2", "image", "Fast Verified Delivery", "Clear sizing guide, 30-day warranty", "10% off", "Shop Now", "en", "ad_101_hero.png", 0),
                ("AD_102", "CR_102", "CLIENT_A", "CAMP_RETAIL_1", "v1", "video", "Flash Sale Today", "Limited stock clearance", "40% off", "Buy Fast", "en", "missing_video.mp4", 0),
                ("AD_103", "CR_103", "CLIENT_A", "CAMP_RETAIL_1", "v1", "image", "Shop Worldwide", "Same-day dispatch", "Free ship", "Order", "en", "", 0),
                ("AD_COMP_1", "CR_PEER_1", "CLIENT_Z", "CAMP_OTHER", "v1", "image", "Peer Benchmark Ad", "Free returns", "15% off", "Explore", "en", "", 1),
            ],
        )

    # 6. ad_limits.sqlite
    with sqlite3.connect(ds / "ad_limits.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE limits (
                ad_id TEXT PRIMARY KEY,
                campaign_id TEXT,
                max_spend_usd REAL,
                fulfillment_limit INTEGER
            )
            """
        )
        conn.executemany(
            "INSERT INTO limits VALUES (?,?,?,?)",
            [
                ("AD_101", "CAMP_RETAIL_1", 2200.0, 200),
                ("AD_102", "CAMP_RETAIL_1", 2000.0, 200),
                ("AD_103", "CAMP_RETAIL_1", 1500.0, 150),
            ],
        )

    # 7. delivery_report.sqlite (includes one post-cutoff delivery DEL_POST!)
    with sqlite3.connect(ds / "delivery_report.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE deliveries (
                delivery_id TEXT PRIMARY KEY,
                scope_id TEXT,
                ad_id TEXT,
                report_date TEXT,
                impressions INTEGER,
                clicks INTEGER,
                spend_usd REAL
            )
            """
        )
        conn.executemany(
            "INSERT INTO deliveries VALUES (?,?,?,?,?,?,?)",
            [
                ("DEL_1", "SC_101", "AD_101", "2026-10-10", 50000, 1200, 900.0),
                ("DEL_2", "SC_102", "AD_102", "2026-10-11", 40000, 1800, 800.0),
                ("DEL_3", "SC_103", "AD_103", "2026-10-12", 20000, 900, 400.0),
                ("DEL_POST", "SC_102", "AD_101", "2026-10-20", 90000, 3000, 100.0),
            ],
        )

    # 8. outcome_reports.sqlite
    with sqlite3.connect(ds / "outcome_reports.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE outcome_funnel (
                report_id TEXT PRIMARY KEY,
                delivery_id TEXT,
                published_at TEXT,
                starts INTEGER,
                confirmed_outcomes INTEGER,
                fulfilled_orders INTEGER,
                qualified_downloads INTEGER,
                net_value_usd REAL
            )
            """
        )
        conn.executemany(
            "INSERT INTO outcome_funnel VALUES (?,?,?,?,?,?,?,?)",
            [
                ("OUT_1", "DEL_1", "2026-10-12", 200, 45, 45, 0, 3600.0),
                ("OUT_2", "DEL_2", "2026-10-13", 300, 50, 50, 0, 2800.0),
                ("OUT_3", "DEL_3", "2026-10-13", 150, 40, 40, 0, 3200.0),
                ("OUT_POST", "DEL_POST", "2026-10-22", 500, 100, 100, 0, 9000.0),
            ],
        )

    # 9. secondary_reports.sqlite (AD_102 breaches return rate 12% > 8%!)
    with sqlite3.connect(ds / "secondary_reports.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE secondary_metrics (
                report_id TEXT PRIMARY KEY,
                delivery_id TEXT,
                published_at TEXT,
                returned_orders INTEGER,
                fulfilled_orders INTEGER,
                return_rate REAL
            )
            """
        )
        conn.executemany(
            "INSERT INTO secondary_metrics VALUES (?,?,?,?,?,?)",
            [
                ("SEC_1", "DEL_1", "2026-10-14", 2, 45, 0.0444),
                ("SEC_2", "DEL_2", "2026-10-14", 6, 50, 0.12),
                ("SEC_3", "DEL_3", "2026-10-14", 1, 40, 0.025),
                ("SEC_POST", "DEL_POST", "2026-10-23", 1, 100, 0.01),
            ],
        )

    # 10. ab_tests.sqlite (confounded test where both market/placement and copy changed)
    with sqlite3.connect(ds / "ab_tests.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE ab_comparisons (
                test_id TEXT PRIMARY KEY,
                campaign_id TEXT,
                control_ad_id TEXT,
                variant_ad_id TEXT,
                control_delivery_id TEXT,
                variant_delivery_id TEXT,
                published_at TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO ab_comparisons VALUES ('AB_1', 'CAMP_RETAIL_1', 'AD_102', 'AD_101', 'DEL_2', 'DEL_1', '2026-10-14')"
        )

    # 11. video_segment_metrics.sqlite
    with sqlite3.connect(ds / "video_segment_metrics.sqlite") as conn:
        conn.execute(
            """
            CREATE TABLE segments (
                segment_id TEXT PRIMARY KEY,
                ad_id TEXT,
                creative_id TEXT,
                start_sec REAL,
                end_sec REAL,
                scene_description TEXT,
                retention_rate REAL,
                drop_off_rate REAL,
                has_product_demo INTEGER
            )
            """
        )
        conn.executemany(
            "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?)",
            [
                ("SEG_1", "AD_102", "CR_102", 0.0, 3.0, "Generic lifestyle intro", 0.55, 0.45, 0),
                ("SEG_2", "AD_102", "CR_102", 3.0, 8.0, "Product demonstration", 0.40, 0.15, 1),
            ],
        )

    return ds
