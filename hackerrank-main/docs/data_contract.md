# AdPilot AI Data & Output Contract

## Expected Input Dataset (`dataset/`)

| File / Directory | Purpose |
| --- | --- |
| `marketing_requests.csv` | Scored requests with `case_id`, `campaign_id`, `as_of` cutoff, budget, objective, protected limit |
| `sample_marketing_requests.csv` | Calibration sample requests |
| `sample_output.csv` | Worked sample output plans |
| `output.csv` | Authoritative CSV header template |
| `output_json.md` | Field guide for JSON array cells |
| `campaign_briefs/` | Campaign objective, audience, qualifying outcome, budget, deadline |
| `case_scopes.sqlite` | Eligible/ineligible scopes, markets, audiences, placements, spend limits |
| `ad_limits.sqlite` | Per-ad spend and fulfillment capacity limits |
| `ads.sqlite` | Client and peer/competitor ad creative catalog |
| `media/` | Image and video creative files |
| `delivery_report.sqlite` | Impressions, clicks, spend, delivery dates |
| `outcome_reports.sqlite` | Starts, confirmed outcomes, fulfilled orders, qualified downloads, net value |
| `secondary_reports.sqlite` | Protected metric observations (e.g. returns, cost per download) |
| `ab_tests.sqlite` | Completed A/B test arms and dates |
| `video_segment_metrics.sqlite` | Timestamped retention and product demo metrics |

## Output CSV Schema (`outputs/output.csv`)

Exact 8 columns:
`case_id, allocations_json, unallocated_budget_usd, decision_metrics_json, creative_recommendations_json, comparisons_json, evidence_refs_json, rationale`

- Every `*_json` cell is a valid JSON array of objects (`[]` when empty).
- `unallocated_budget_usd = client_budget_usd - sum(allocations_json[*].allocated_budget_usd)`.
- Future proposed A/B test costs are never subtracted from `unallocated_budget_usd`.
