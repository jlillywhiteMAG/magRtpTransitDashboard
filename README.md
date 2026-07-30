# Transit Scenario Process Metrics (First Draft)

This folder contains a first-draft pipeline to compare transit results:

- Between routes (or mode-route classes) within a scenario
- Between scenarios for a given route

It also provides an interactive dashboard for quick exploration.

## Primary Input (Now Used)

The scripts now primarily read route boarding summaries from:

- `Scen*/4_ModeChoice/3_TransitAssign/*_transit_brding_summary_route.csv`

Expected columns include:

- `Name` (route)
- `Period` (for example `pk`, `ok`)
- `TrainBusMiles`
- `Boardings`

Metrics are aggregated by `scenario + route` across all periods found in the file,
then used for:

- Total boardings by route
- Boardings per mile by route
- Within-scenario route comparisons
- Cross-scenario route comparisons for each route

## Secondary/Fallback Inputs

If route boarding summary files are not found, the scripts can fall back to:

- `4_ModeChoice/**/**RegionShares_Daily.csv`
- `4_ModeChoice/**/DISTSML_Daily_AutoTransit.csv`

From these files, it builds:

- Scenario-level total daily transit ridership
- Mode/route-class ridership (LCL, COR, BRT, EXP, LRT, CRT when available)

## Optional Manual Route-Level Input

Some runs may still require manual supplementation for specific routes.

To enable these metrics, populate:

- `input/route_metrics_template.csv` (copy to `input/route_metrics.csv`)

Expected columns are documented in the template.

## Setup

From this `ProcessMetrics` folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Build Metric Tables

```powershell
python generate_metrics.py --root .. --output output
```

For Streamlit Cloud deployment, generate map-ready precomputed files too:

```powershell
python generate_metrics.py --root .. --output output --include-route-map
```

Generated files:

- `output/scenario_summary.csv`
- `output/route_metrics.csv`
- `output/stop_activity.csv`
- `output/route_link_map.csv` (when `--include-route-map` is used)

## Launch Dashboard

```powershell
streamlit run app.py
```

In the sidebar, prefer:

- `Data source mode`: `Precomputed output files`
- `Output directory`: `output`

This is the recommended mode for hosted/cloud deployments.

Use the controls to:

- Compare routes within a selected scenario
- Compare a selected route across scenarios
- Review scenario-level transit ridership

## Utah County-Only Filter

The dashboard can enforce a Utah County-only route scope using:

- `input/utah_county_routes.csv`

Required column:

- `route_id`

Behavior:

- With `Strict Utah County only` enabled (default), the dashboard stops if the
    allowlist file is missing or empty.
- When present, only routes listed in the file appear in comparisons and
    scenario totals are recomputed from the filtered routes.

Update `input/utah_county_routes.csv` as needed to match your final county route set.

## Notes

- This is a first draft focused on portability and robustness across file patterns.
- If your model run exports richer route outputs (e.g., route boardings and route miles),
  wire that file into `input/route_metrics.csv` to unlock stronger route metrics.

## Deploy To Streamlit Community Cloud

1. Push `ProcessMetrics` to a GitHub repository.
2. Ensure these files are committed:
    - `app.py`
    - `requirements.txt`
    - `process_metrics/`
    - `output/scenario_summary.csv`
    - `output/route_metrics.csv`
    - `output/stop_activity.csv`
    - `output/route_link_map.csv` (for map support in precomputed mode)
    - `input/utah_county_routes.csv` (if strict county filtering is enabled)
3. In Streamlit Community Cloud, create an app pointing to `ProcessMetrics/app.py`.
4. After deploy, open the app and confirm:
    - `Data source mode` = `Precomputed output files`
    - `Output directory` = `output`

If your data is too large or not public, use Azure (App Service/Container Apps) and private storage instead of Streamlit Community Cloud.
