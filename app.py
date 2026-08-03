from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from process_metrics.pipeline import (
    build_metrics_tables,
    build_route_link_map_table,
    build_stop_activity_table,
)


try:
    import pyarrow as _pa  # noqa: F401

    PYARROW_OK = True
except Exception as exc:  # pragma: no cover - environment dependent
    PYARROW_OK = False
    PYARROW_ERROR_TEXT = str(exc)


def show_table(df: pd.DataFrame, *, key: str, max_preview_rows: int = 250) -> None:
    if PYARROW_OK:
        st.dataframe(df, use_container_width=True, hide_index=True)
        return

    preview = df.head(max_preview_rows)
    st.markdown(preview.to_html(index=False), unsafe_allow_html=True)
    if len(df) > max_preview_rows:
        st.caption(
            f"Showing first {max_preview_rows} rows (full table hidden because pyarrow is unavailable)."
        )


def load_route_allowlist(path_text: str) -> set[str]:
    path = Path(path_text)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path

    if not path.exists():
        return set()

    df = pd.read_csv(path)
    if "route_id" not in df.columns:
        return set()

    return {
        str(route_id).strip().upper()
        for route_id in df["route_id"].dropna().tolist()
        if str(route_id).strip()
    }


def apply_route_allowlist_filter(
    route_metrics: pd.DataFrame,
    scenario_summary: pd.DataFrame,
    allowlist: set[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if route_metrics.empty or not allowlist:
        return route_metrics, scenario_summary

    filtered = route_metrics.copy()
    filtered["_route_norm"] = filtered["route_id"].astype(str).str.strip().str.upper()
    filtered = filtered.loc[filtered["_route_norm"].isin(allowlist)].copy()
    filtered = filtered.drop(columns=["_route_norm"])

    if filtered.empty:
        return filtered, pd.DataFrame(columns=["scenario", "total_daily_ridership", "source"])

    scenario_from_filtered = (
        filtered.groupby("scenario", as_index=False)["total_daily_ridership"]
        .sum()
        .assign(source="utah_county_route_filter")
    )
    return filtered, scenario_from_filtered


st.set_page_config(
    page_title="Transit Scenario Metrics",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.title("Transit Scenario Metrics Dashboard")
st.caption(
    "Compare route boardings within scenarios and across scenarios. "
    "Boardings and boardings-per-mile are sourced from transit boarding summary route files."
)

st.subheader("Scenario Guide")
st.markdown(
    "Scenarios are organized as paired alternatives for competing projects, plus all-project variants."
)

scenario_guide = pd.DataFrame(
    [
        {
            "Scenario": "Scen1",
            "Project Set": "Competing-project alternative A",
            "Mode Assumption": "Mixed transit modes (for example: light rail, BRT, enhanced bus)",
            "How It Differs": "Includes one project when two projects are expected to compete for riders.",
        },
        {
            "Scenario": "Scen2",
            "Project Set": "Competing-project alternative B",
            "Mode Assumption": "Mixed transit modes (for example: light rail, BRT, enhanced bus)",
            "How It Differs": "Includes the competing project not included in Scen1.",
        },
        {
            "Scenario": "Scen3",
            "Project Set": "Same project list as Scen1",
            "Mode Assumption": "All projects modeled as enhanced bus",
            "How It Differs": "Enhanced-bus version of Scen1.",
        },
        {
            "Scenario": "Scen4",
            "Project Set": "Same project list as Scen2",
            "Mode Assumption": "All projects modeled as enhanced bus",
            "How It Differs": "Enhanced-bus version of Scen2.",
        },
        {
            "Scenario": "Scen5",
            "Project Set": "All projects included",
            "Mode Assumption": "Mixed transit modes",
            "How It Differs": "Full build with mode-specific assumptions.",
        },
        {
            "Scenario": "Scen6",
            "Project Set": "All projects included",
            "Mode Assumption": "All projects modeled as enhanced bus",
            "How It Differs": "Enhanced-bus version of full build (Scen5).",
        },
    ]
)
show_table(scenario_guide, key="scenario_guide", max_preview_rows=20)

if not PYARROW_OK:
    st.warning(
        "pyarrow could not be loaded, so interactive data grids are disabled. "
        "Charts and CSV download still work. "
        "To fix the environment, run: pip install --upgrade --force-reinstall pyarrow"
    )
    st.caption(f"pyarrow import error: {PYARROW_ERROR_TEXT}")


@st.cache_data(show_spinner=False)
def load_data(
    root_dir: str,
    route_input_csv: str,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    scenario_summary, route_metrics = build_metrics_tables(Path(root_dir), Path(route_input_csv))
    stop_activity = build_stop_activity_table(Path(root_dir))
    return scenario_summary, route_metrics, stop_activity


@st.cache_data(show_spinner=False)
def load_route_map_data(root_dir: str, scenario: str) -> pd.DataFrame:
    return build_route_link_map_table(Path(root_dir), scenario=scenario)


@st.cache_data(show_spinner=False)
def load_data_from_output_dir(output_dir: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    base = Path(output_dir)
    if not base.is_absolute():
        base = Path(__file__).resolve().parent / base

    scenario_file = base / "scenario_summary.csv"
    route_file = base / "route_metrics.csv"
    stop_file = base / "stop_activity.csv"

    scenario_summary = pd.read_csv(scenario_file) if scenario_file.exists() else pd.DataFrame()
    route_metrics = pd.read_csv(route_file) if route_file.exists() else pd.DataFrame()
    stop_activity = pd.read_csv(stop_file) if stop_file.exists() else pd.DataFrame()
    return scenario_summary, route_metrics, stop_activity


@st.cache_data(show_spinner=False)
def load_route_map_data_from_output_dir(output_dir: str, scenario: str) -> pd.DataFrame:
    base = Path(output_dir)
    if not base.is_absolute():
        base = Path(__file__).resolve().parent / base

    map_file = base / "route_link_map.csv"
    if not map_file.exists():
        return pd.DataFrame()

    df = pd.read_csv(map_file, low_memory=False)
    if df.empty:
        return df

    for col in ["route_dir", "link_seq", "shape_link_seq", "riders", "distance"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    for col in ["lons", "lats"]:
        if col in df.columns:
            # Stored as stringified Python lists in CSV.
            df[col] = df[col].apply(
                lambda x: []
                if pd.isna(x)
                else [float(v) for v in str(x).strip("[]").split(",") if str(v).strip()]
            )

    if "scenario" in df.columns:
        df = df[df["scenario"].astype(str).str.lower() == scenario.lower()].copy()
    return df


def riders_to_color(
    value: float,
    vmin: float,
    vmax: float,
    colorscale: str = "Viridis",
) -> str:
    if vmax <= vmin:
        return px.colors.sample_colorscale(colorscale, [0.5])[0]
    ratio = (value - vmin) / (vmax - vmin)
    ratio = min(1.0, max(0.0, ratio))
    return px.colors.sample_colorscale(colorscale, [ratio])[0]


def scenario_options_from_sources(
    root_dir: str,
    route_metrics: pd.DataFrame,
    stop_activity: pd.DataFrame,
) -> list[str]:
    scenarios: list[str] = []

    if "scenario" in route_metrics.columns:
        scenarios.extend(
            route_metrics["scenario"].dropna().astype(str).str.strip().tolist()
        )

    if "scenario" in stop_activity.columns:
        scenarios.extend(
            stop_activity["scenario"].dropna().astype(str).str.strip().tolist()
        )

    root_path = Path(root_dir)
    if not root_path.is_absolute():
        root_path = Path(__file__).resolve().parent / root_path

    if root_path.exists():
        for p in root_path.glob("Scen*"):
            if p.is_dir():
                scenarios.append(p.name)

    return sorted({s for s in scenarios if s})


def render_route_ridership_map_section(
    root_dir: str,
    output_dir: str,
    data_mode: str,
    route_metrics: pd.DataFrame,
    stop_activity: pd.DataFrame,
    allowlist: set[str],
) -> None:
    st.subheader("Route Ridership Map")
    map_scenarios = scenario_options_from_sources(root_dir, route_metrics, stop_activity)
    if not map_scenarios:
        st.info("No scenarios available for map display.")
        return

    map_sel_scenario = st.selectbox("Scenario (map)", map_scenarios, key="map_scenario")
    map_all_routes = st.checkbox(
        "Show all routes in scenario",
        value=True,
        key="map_all_routes",
    )

    cstyle1, cstyle2 = st.columns(2)
    with cstyle1:
        basemap_style = st.selectbox(
            "Basemap",
            ["carto-positron", "open-street-map", "white-bg"],
            index=0,
            key="map_basemap_style",
        )
    with cstyle2:
        map_colorscale = st.selectbox(
            "Line color scale",
            ["Viridis", "Plasma", "Turbo", "Cividis"],
            index=3,
            key="map_colorscale",
        )

    if data_mode == "Precomputed output files":
        route_map = load_route_map_data_from_output_dir(output_dir, map_sel_scenario)
    else:
        route_map = load_route_map_data(root_dir, map_sel_scenario)

    if allowlist and not route_map.empty:
        route_map = route_map[
            route_map["route_id"].astype(str).str.strip().str.upper().isin(allowlist)
        ].copy()

    if route_map.empty:
        st.info(
            "No route geometry/ridership rows found for this scenario. "
            "Check Transit_Link.shp and transit_rider_summary_link.csv files."
        )
        return

    if map_all_routes:
        route_links = route_map.copy()
        map_title_route_text = "All Routes"
    else:
        map_routes = sorted(route_map["route_id"].dropna().unique().tolist())
        map_sel_route = st.selectbox("Route (map)", map_routes, key="map_route")
        route_links = route_map[route_map["route_id"] == map_sel_route].copy()
        map_title_route_text = map_sel_route

    cmap1, cmap2, cmap3 = st.columns(3)
    with cmap1:
        map_periods = sorted(route_links["period"].dropna().unique().tolist())
        default_period_index = map_periods.index("pk") if "pk" in map_periods else 0
        map_sel_period = st.selectbox(
            "Period (map)",
            map_periods,
            index=default_period_index,
            key="map_period",
        )
    with cmap2:
        map_route_dirs = sorted(route_links["route_dir"].dropna().unique().tolist())
        map_sel_route_dir = st.selectbox("RouteDir (map)", map_route_dirs, key="map_route_dir")
    with cmap3:
        map_metric = st.selectbox(
            "Link value",
            ["Total Ridership", "Ridership per Mile"],
            index=0,
            key="map_metric",
        )

    map_df = route_links[
        (route_links["period"] == map_sel_period)
        & (route_links["route_dir"] == map_sel_route_dir)
    ].copy()

    if map_df.empty:
        st.info("No route links for that scenario/route/period/RouteDir combination.")
        return

    map_df = map_df.sort_values(["link_seq", "shape_link_seq"])
    map_df = (
        map_df.groupby(["route_id", "link_id", "link_seq"], as_index=False)
        .agg({"riders": "max", "distance": "max", "lons": "first", "lats": "first"})
        .sort_values(["route_id", "link_seq"])
    )

    if map_metric == "Ridership per Mile":
        map_df["metric_value"] = map_df["riders"] / map_df["distance"]
        map_df.loc[
            map_df["distance"].isna() | (map_df["distance"] <= 0),
            "metric_value",
        ] = None
        metric_label = "Ridership per Mile"
    else:
        map_df["metric_value"] = map_df["riders"]
        metric_label = "Ridership"

    map_df["riders_per_mile"] = map_df["riders"] / map_df["distance"]
    map_df.loc[
        map_df["distance"].isna() | (map_df["distance"] <= 0),
        "riders_per_mile",
    ] = None

    valid_metric = map_df["metric_value"].dropna()
    if valid_metric.empty:
        st.info(
            "No valid link values found for the selected metric. "
            "Try Total Ridership or confirm link distances are available."
        )
        map_df = map_df.iloc[0:0].copy()

    vmin = float(valid_metric.min()) if not valid_metric.empty else 0.0
    vmax = float(valid_metric.max()) if not valid_metric.empty else 1.0

    all_lons: list[float] = []
    all_lats: list[float] = []
    fig_map = go.Figure()

    render_fast_mode = map_all_routes or len(map_df) > 2500

    if render_fast_mode:
        # Fast mode batches many link geometries into a few traces to keep the UI responsive.
        n_bins = min(8, max(1, int(valid_metric.nunique())))
        if n_bins == 1:
            map_df["_rider_bin"] = 0
        else:
            map_df["_rider_bin"] = pd.qcut(
                map_df["metric_value"].rank(method="first"),
                q=n_bins,
                labels=False,
                duplicates="drop",
            )

        bin_ids = sorted(map_df["_rider_bin"].dropna().astype(int).unique().tolist())
        for bin_id in bin_ids:
            sub = map_df.loc[map_df["_rider_bin"] == bin_id]
            if sub.empty:
                continue

            frac = 0.5 if len(bin_ids) == 1 else (bin_id / max(1, (len(bin_ids) - 1)))
            color = px.colors.sample_colorscale(map_colorscale, [frac])[0]
            width = 2.0 + (5.0 * frac)

            bin_lons: list[float | None] = []
            bin_lats: list[float | None] = []

            for row in sub.itertuples(index=False):
                lons = list(row.lons)
                lats = list(row.lats)
                if not lons or not lats:
                    continue

                all_lons.extend(lons)
                all_lats.extend(lats)

                bin_lons.extend(lons)
                bin_lons.append(None)
                bin_lats.extend(lats)
                bin_lats.append(None)

            if bin_lons and bin_lats:
                fig_map.add_trace(
                    go.Scattermapbox(
                        lon=bin_lons,
                        lat=bin_lats,
                        mode="lines",
                        line={"color": color, "width": width},
                        hoverinfo="skip",
                        showlegend=False,
                    )
                )

        # Keep hover popups in fast mode via one lightweight point layer.
        hover_enabled = st.checkbox(
            "Enable popups in fast mode",
            value=True,
            key="map_fast_mode_hover",
            help="Adds midpoint hover points for link details while keeping batched line rendering.",
        )
        max_hover_points = 5000
        hover_df = map_df.head(max_hover_points)
        if hover_enabled and not hover_df.empty:
            hover_lons: list[float] = []
            hover_lats: list[float] = []
            hover_route: list[str] = []
            hover_link: list[str] = []
            hover_seq: list[float] = []
            hover_riders: list[float] = []
            hover_rpm: list[float] = []
            hover_metric_value: list[float] = []

            for row in hover_df.itertuples(index=False):
                lons = list(row.lons)
                lats = list(row.lats)
                if not lons or not lats:
                    continue

                if pd.isna(row.metric_value):
                    continue

                mid_idx = len(lons) // 2
                hover_lons.append(float(lons[mid_idx]))
                hover_lats.append(float(lats[mid_idx]))
                hover_route.append(str(row.route_id))
                hover_link.append(str(row.link_id))
                hover_seq.append(float(row.link_seq))
                hover_riders.append(float(row.riders))
                hover_rpm.append(
                    float(row.riders_per_mile) if pd.notna(row.riders_per_mile) else float("nan")
                )
                hover_metric_value.append(float(row.metric_value))

            if hover_lons and hover_lats:
                fig_map.add_trace(
                    go.Scattermapbox(
                        lon=hover_lons,
                        lat=hover_lats,
                        mode="markers",
                        marker={"size": 8, "color": "rgba(0,0,0,0)", "opacity": 0.01},
                        customdata=list(
                            zip(
                                hover_route,
                                hover_link,
                                hover_seq,
                                hover_riders,
                                hover_rpm,
                                hover_metric_value,
                            )
                        ),
                        hovertemplate=(
                            "Route: %{customdata[0]}<br>"
                            "Link: %{customdata[1]}<br>"
                            "LinkSeq: %{customdata[2]}<br>"
                            "Riders: %{customdata[3]:,.1f}<br>"
                            "Riders/Mile: %{customdata[4]:,.2f}<br>"
                            + metric_label
                            + ": %{customdata[5]:,.2f}<extra></extra>"
                        ),
                        showlegend=False,
                    )
                )

            if len(map_df) > max_hover_points:
                st.caption(
                    f"Popups shown for first {max_hover_points:,} links in fast mode to keep performance responsive."
                )

        st.caption(
            "Performance mode is active for this view: links are batched to avoid freezing "
            "when many routes are displayed at once."
        )
    else:
        for row in map_df.itertuples(index=False):
            lons = list(row.lons)
            lats = list(row.lats)
            if not lons or not lats:
                continue

            metric_val = row.metric_value
            if pd.isna(metric_val):
                continue

            metric_val_num = float(metric_val)
            rpm_val = row.riders_per_mile
            rpm_text = f"{float(rpm_val):,.2f}" if pd.notna(rpm_val) else "n/a"
            color = riders_to_color(metric_val_num, vmin, vmax, map_colorscale)
            width_ratio = 0.5 if vmax <= vmin else (metric_val_num - vmin) / (vmax - vmin)
            width = 2.0 + (6.0 * width_ratio)

            all_lons.extend(lons)
            all_lats.extend(lats)

            fig_map.add_trace(
                go.Scattermapbox(
                    lon=lons,
                    lat=lats,
                    mode="lines",
                    line={"color": color, "width": width},
                    hovertemplate=(
                        f"Route: {row.route_id}<br>"
                        f"Link: {row.link_id}<br>"
                        f"LinkSeq: {row.link_seq}<br>"
                        f"Riders: {float(row.riders):,.1f}<br>"
                        f"Riders/Mile: {rpm_text}<br>"
                        f"{metric_label}: {metric_val_num:,.2f}<extra></extra>"
                    ),
                    showlegend=False,
                )
            )

    if not all_lons or not all_lats:
        st.info("No mappable coordinates found for selected route links.")
        return

    center_lon = sum(all_lons) / len(all_lons)
    center_lat = sum(all_lats) / len(all_lats)

    # Add a hidden marker so the riders colorbar is visible.
    fig_map.add_trace(
        go.Scattermapbox(
            lon=[center_lon],
            lat=[center_lat],
            mode="markers",
            marker={
                "size": 0.1,
                "color": [vmin],
                "colorscale": map_colorscale,
                "cmin": vmin,
                "cmax": vmax,
                "showscale": True,
                "colorbar": {"title": metric_label},
            },
            opacity=0.0,
            hoverinfo="skip",
            showlegend=False,
        )
    )

    fig_map.update_layout(
        title=(
            f"{map_title_route_text} {metric_label.lower()} in {map_sel_scenario} "
            f"({map_sel_period}, RouteDir {map_sel_route_dir})"
        ),
        mapbox={
            "style": basemap_style,
            "center": {"lat": center_lat, "lon": center_lon},
            "zoom": 9 if map_all_routes else 11,
        },
        margin={"l": 0, "r": 0, "t": 48, "b": 0},
    )
    st.plotly_chart(
        fig_map,
        use_container_width=True,
        config={"scrollZoom": True},
    )

    show_table(
        map_df[
            [
                "route_id",
                "link_seq",
                "link_id",
                "distance",
                "riders",
                "riders_per_mile",
            ]
        ]
        .rename(
            columns={
                "riders": "Ridership",
                "riders_per_mile": "Ridership per Mile",
            }
        )
        .sort_values(
            ["route_id", "link_seq"]
        ),
        key="route_link_map_table",
    )


with st.sidebar:
    st.header("Inputs")
    root_dir = st.text_input("Root directory", value="..")
    route_input_csv = st.text_input(
        "Optional route metrics CSV",
        value="input/route_metrics.csv",
    )
    data_mode = st.selectbox(
        "Data source mode",
        ["Precomputed output files", "Scan scenario folders"],
        index=0,
        help=(
            "Use precomputed output files for Streamlit Cloud and faster startup. "
            "Use scan mode only when local scenario folders are available."
        ),
    )
    output_dir = st.text_input(
        "Output directory (for precomputed mode)",
        value="output",
    )
    route_allowlist_csv = st.text_input(
        "Utah County route allowlist CSV",
        value="input/utah_county_routes.csv",
    )
    strict_utah_county_only = st.checkbox(
        "Strict Utah County only",
        value=True,
        help=(
            "When enabled, the dashboard stops if no Utah County allowlist is found. "
            "This prevents showing non-county routes by accident."
        ),
    )
    refresh = st.button("Refresh Data")

if refresh:
    st.cache_data.clear()

if data_mode == "Precomputed output files":
    scenario_summary, route_metrics, stop_activity = load_data_from_output_dir(output_dir)
else:
    scenario_summary, route_metrics, stop_activity = load_data(root_dir, route_input_csv)

allowlist = load_route_allowlist(route_allowlist_csv)
if strict_utah_county_only and not allowlist:
    st.error(
        "Utah County route allowlist is empty or missing. "
        "Populate input/utah_county_routes.csv with a route_id column."
    )
    st.stop()

if allowlist:
    route_metrics, scenario_summary = apply_route_allowlist_filter(
        route_metrics,
        scenario_summary,
        allowlist,
    )
    if not stop_activity.empty:
        stop_activity = stop_activity[
            stop_activity["route_id"].astype(str).str.strip().str.upper().isin(allowlist)
        ].copy()
    st.caption(f"Utah County filter active: {len(allowlist)} routes in allowlist.")

if route_metrics.empty:
    st.warning(
        "No metric tables were produced. Check scenario paths and available outputs."
    )
    st.stop()

render_route_ridership_map_section(
    root_dir=root_dir,
    output_dir=output_dir,
    data_mode=data_mode,
    route_metrics=route_metrics,
    stop_activity=stop_activity,
    allowlist=allowlist,
)

st.subheader("Route / Mode Comparisons")
if route_metrics.empty:
    st.info(
        "No route-level rows found. Add input/route_metrics.csv or verify RegionShares files."
    )
else:
    c1, c2 = st.columns(2)

    with c1:
        scenarios = sorted(route_metrics["scenario"].dropna().unique().tolist())
        selected_scenario = st.selectbox("Scenario (within-scenario comparison)", scenarios)
        in_scen = route_metrics.loc[route_metrics["scenario"] == selected_scenario].copy()
        in_scen = in_scen.sort_values("total_daily_ridership", ascending=False)

        fig_route_in = px.bar(
            in_scen,
            x="route_id",
            y="total_daily_ridership",
            hover_data=["route_name", "source"],
            title=f"Route Boardings in {selected_scenario}",
        )
        st.plotly_chart(fig_route_in, use_container_width=True)

    with c2:
        routes = sorted(route_metrics["route_id"].dropna().unique().tolist())
        selected_route = st.selectbox("Route (cross-scenario comparison)", routes)
        cross = route_metrics.loc[route_metrics["route_id"] == selected_route].copy()
        cross = cross.sort_values("scenario")

        fig_route_cross = px.bar(
            cross,
            x="scenario",
            y="total_daily_ridership",
            hover_data=["route_name", "source"],
            title=f"{selected_route}: Boardings Across Scenarios",
        )
        st.plotly_chart(fig_route_cross, use_container_width=True)

    c3, c4 = st.columns(2)

    with c3:
        in_scen_bpm = in_scen.dropna(subset=["boardings_per_mile"]).copy()
        if in_scen_bpm.empty:
            st.info(f"No boardings-per-mile values available in {selected_scenario}.")
        else:
            in_scen_bpm = in_scen_bpm.sort_values("boardings_per_mile", ascending=False)
            fig_route_in_bpm = px.bar(
                in_scen_bpm,
                x="route_id",
                y="boardings_per_mile",
                hover_data=["route_name", "boardings", "revenue_miles"],
                title=f"Boardings per Mile in {selected_scenario}",
            )
            st.plotly_chart(fig_route_in_bpm, use_container_width=True)

    with c4:
        cross_bpm = cross.dropna(subset=["boardings_per_mile"]).copy()
        if cross_bpm.empty:
            st.info(f"No boardings-per-mile values available for {selected_route}.")
        else:
            fig_route_cross_bpm = px.bar(
                cross_bpm,
                x="scenario",
                y="boardings_per_mile",
                hover_data=["route_name", "boardings", "revenue_miles"],
                title=f"{selected_route}: Boardings per Mile Across Scenarios",
            )
            st.plotly_chart(fig_route_cross_bpm, use_container_width=True)

    bpm_rows = route_metrics.dropna(subset=["boardings_per_mile"])
    if not bpm_rows.empty:
        st.subheader("Boardings per Mile by Route and Scenario")
        heatmap_df = bpm_rows.pivot_table(
            index="route_id",
            columns="scenario",
            values="boardings_per_mile",
            aggfunc="mean",
        )
        if not heatmap_df.empty:
            fig_heat = px.imshow(
                heatmap_df,
                aspect="auto",
                labels={"x": "Scenario", "y": "Route", "color": "Boardings/Mile"},
                title="Boardings per Mile Heatmap",
            )
            st.plotly_chart(fig_heat, use_container_width=True)

        st.subheader("Route Metrics Table")
        bpm_rows_sorted = bpm_rows.sort_values(
            ["scenario", "boardings_per_mile"],
            ascending=[True, False],
        )
        show_table(bpm_rows_sorted, key="route_metrics_bpm")

    else:
        st.subheader("Route Metrics Table")
        show_table(route_metrics, key="route_metrics_no_bpm")

    csv_bytes = route_metrics.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="Download route metrics CSV",
        data=csv_bytes,
        file_name="route_metrics_dashboard_export.csv",
        mime="text/csv",
    )

st.subheader("Stop-Level Boardings and Alightings")
if stop_activity.empty:
    st.info(
        "No stop-level activity rows found. Check *_transit_brding_summary_node.csv and "
        "*_transit_rider_summary_link.csv availability."
    )
else:
    stop_scenarios = sorted(stop_activity["scenario"].dropna().unique().tolist())
    stop_sel_scenario = st.selectbox(
        "Scenario (stop profile)",
        stop_scenarios,
        key="stop_scenario",
    )

    stop_for_scenario = stop_activity[stop_activity["scenario"] == stop_sel_scenario].copy()
    stop_routes = sorted(stop_for_scenario["route_id"].dropna().unique().tolist())
    stop_sel_route = st.selectbox("Route (stop profile)", stop_routes, key="stop_route")

    route_stops = stop_for_scenario[stop_for_scenario["route_id"] == stop_sel_route].copy()

    cstop1, cstop2 = st.columns(2)
    with cstop1:
        periods = sorted(route_stops["period"].dropna().unique().tolist())
        sel_period = st.selectbox("Period", periods, key="stop_period")
    with cstop2:
        route_dirs = sorted(route_stops["route_dir"].dropna().unique().tolist())
        sel_route_dir = st.selectbox("RouteDir", route_dirs, key="stop_route_dir")

    chart_df = route_stops[
        (route_stops["period"] == sel_period)
        & (route_stops["route_dir"] == sel_route_dir)
    ].copy()

    if chart_df.empty:
        st.info("No stop rows for that scenario/route/period/RouteDir combination.")
    else:
        chart_df = (
            chart_df.groupby(["stop_seq", "node_id"], as_index=False)[
                ["boardings", "alightings", "net_boardings"]
            ]
            .sum()
            .sort_values("stop_seq")
        )
        long_df = chart_df.melt(
            id_vars=["stop_seq", "node_id"],
            value_vars=["boardings", "alightings"],
            var_name="metric",
            value_name="value",
        )

        fig_stops = px.bar(
            long_df,
            x="stop_seq",
            y="value",
            color="metric",
            barmode="group",
            hover_data=["node_id"],
            title=(
                f"{stop_sel_route} stop profile in {stop_sel_scenario} "
                f"({sel_period}, RouteDir {sel_route_dir}, all directions)"
            ),
            labels={"stop_seq": "Stop Order", "value": "Passengers"},
        )
        st.plotly_chart(fig_stops, use_container_width=True)

        st.caption(
            "Stop order is derived from link stop flags and link sequence in transit_rider_summary_link."
        )
        show_table(
            chart_df[
                [
                    "stop_seq",
                    "node_id",
                    "boardings",
                    "alightings",
                    "net_boardings",
                ]
            ],
            key="stop_profile_table",
        )

