# Challenge Dataset Directory

Place the official challenge dataset files in this directory before running full-dataset processing (`python run.py process` or via the **Reports & Downloads -> Dataset Upload** panel in the UI).

## Expected Files & Directories

1. `marketing_requests.csv` – Scored marketing requests (e.g. 500 cases)
2. `sample_marketing_requests.csv` – Sample requests for calibration
3. `sample_output.csv` – Worked sample output plans
4. `output.csv` – Submission CSV header template
5. `output_json.md` – JSON output field guide
6. `campaign_briefs/` – Campaign brief documents (objective, audience, qualifying outcome, budget, deadline)
7. `case_scopes.sqlite` – Client and peer markets, audiences, placements, eligibility, and spend limits
8. `ad_limits.sqlite` – Advertisement-level spend and fulfillment limits
9. `ads.sqlite` – Client and competitor creative catalog
10. `media/` – Original creative images and videos
11. `delivery_report.sqlite` – Delivery, engagement, and spending data
12. `outcome_reports.sqlite` – Funnel and outcome reports
13. `secondary_reports.sqlite` – Protected metric reports
14. `ab_tests.sqlite` – Completed A/B comparisons
15. `video_segment_metrics.sqlite` – Video segment engagement data

> **Note:** No fabricated challenge data is stored here. Synthetic test fixtures used for automated verification live strictly inside `backend/tests/fixtures/`.
