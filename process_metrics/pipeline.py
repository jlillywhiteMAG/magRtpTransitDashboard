from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd
import shapefile


TRANSIT_MODE_CODE_TO_NAME = {
    "LCL": "Local Bus",
    "COR": "Core Bus",
    "BRT": "Bus-Rapid Transit",
    "EXP": "Express Bus",
    "LRT": "Light-Rail Transit",
    "CRT": "Commuter-Rail Transit",
}


@dataclass
class RegionSharesResult:
    scenario: str
    scenario_total_ridership: float | None
    route_rows: list[dict]


def _safe_float(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text == "-":
        return None
    text = text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _extract_scenario_from_path(file_path: Path) -> str:
    for part in file_path.parts:
        if re.fullmatch(r"(?i)scen\d+", part):
            return part
    return "UnknownScenario"


def _read_region_shares_rows(file_path: Path) -> pd.DataFrame:
    lines = file_path.read_text(encoding="utf-8", errors="ignore").splitlines()

    header_idx = None
    for i, line in enumerate(lines):
        if line.strip().startswith("TripCategory,"):
            header_idx = i
            break

    if header_idx is None:
        return pd.DataFrame()

    table_lines: list[str] = []
    for line in lines[header_idx:]:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("Model:") or stripped.startswith("Scenario:"):
            break
        table_lines.append(line)

    if not table_lines:
        return pd.DataFrame()

    parsed = list(csv.reader(table_lines))
    if len(parsed) < 2:
        return pd.DataFrame()

    header = [h.strip() for h in parsed[0] if h.strip()]
    rows = []
    for raw in parsed[1:]:
        row = [c.strip() for c in raw]
        if len(row) < len(header):
            row = row + [""] * (len(header) - len(row))
        if len(row) > len(header):
            row = row[: len(header)]
        rows.append(row)

    df = pd.DataFrame(rows, columns=header)
    return df


def _parse_trip_category(trip_category: str) -> tuple[int | None, str]:
    tc = str(trip_category).strip()
    if ")" not in tc:
        return None, tc

    prefix, suffix = tc.split(")", 1)
    prefix = prefix.strip()
    try:
        level = int(prefix)
    except ValueError:
        level = None
    return level, suffix.strip()


def _route_code_from_name(name: str) -> str:
    if "(" in name and ")" in name:
        start = name.find("(") + 1
        end = name.find(")", start)
        code = name[start:end].strip()
        if code:
            return code

    normalized = (
        name.upper()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("/", "_")
        .replace("__", "_")
    )
    return normalized


def parse_region_shares_daily(file_path: Path) -> RegionSharesResult:
    scenario = _extract_scenario_from_path(file_path)
    df = _read_region_shares_rows(file_path)
    if df.empty or "TripCategory" not in df.columns:
        return RegionSharesResult(scenario, None, [])

    if "TOTtrip" not in df.columns:
        return RegionSharesResult(scenario, None, [])

    rows: list[dict] = []
    scenario_total: float | None = None

    for _, row in df.iterrows():
        level, item_name = _parse_trip_category(row["TripCategory"])
        tot = _safe_float(row.get("TOTtrip"))
        if tot is None:
            continue

        if level == 3 and item_name.lower() == "transit":
            scenario_total = tot

        if level == 4:
            route_id = _route_code_from_name(item_name)
            rows.append(
                {
                    "scenario": scenario,
                    "route_id": route_id,
                    "route_name": item_name,
                    "total_daily_ridership": tot,
                    "boardings": None,
                    "revenue_miles": None,
                    "source": "RegionShares_Daily",
                }
            )

    return RegionSharesResult(scenario, scenario_total, rows)


def _sum_present_columns(df: pd.DataFrame, columns: Iterable[str]) -> float:
    total = 0.0
    found = False
    for col in columns:
        if col in df.columns:
            found = True
            total += pd.to_numeric(df[col], errors="coerce").fillna(0.0).sum()
    return total if found else 0.0


def parse_district_summary(file_path: Path) -> tuple[pd.DataFrame, float | None]:
    scenario = _extract_scenario_from_path(file_path)
    df = pd.read_csv(file_path)
    if df.empty:
        return pd.DataFrame(), None

    mode_rows: list[dict] = []
    total = 0.0
    for code, name in TRANSIT_MODE_CODE_TO_NAME.items():
        col = f"ALL_wd{code}"
        ridership = _sum_present_columns(df, [col])
        if ridership > 0:
            mode_rows.append(
                {
                    "scenario": scenario,
                    "route_id": code,
                    "route_name": name,
                    "total_daily_ridership": ridership,
                    "boardings": None,
                    "revenue_miles": None,
                    "source": "DISTSML_Daily_AutoTransit",
                }
            )
            total += ridership

    return pd.DataFrame(mode_rows), (total if total > 0 else None)


def load_manual_route_metrics(file_path: Path) -> pd.DataFrame:
    if not file_path.exists():
        return pd.DataFrame()

    df = pd.read_csv(file_path)
    required = {"scenario", "route_id", "route_name", "total_daily_ridership"}
    if not required.issubset(df.columns):
        raise ValueError(
            "Manual route metrics file is missing required columns: "
            f"{sorted(required)}"
        )

    for col in ["total_daily_ridership", "boardings", "revenue_miles"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = None

    df["source"] = "manual_route_metrics"
    return df[
        [
            "scenario",
            "route_id",
            "route_name",
            "total_daily_ridership",
            "boardings",
            "revenue_miles",
            "source",
        ]
    ]


def _discover_region_shares_files(root_dir: Path) -> list[Path]:
    return sorted(root_dir.glob("Scen*/4_ModeChoice/**/*RegionShares_Daily.csv"))


def _discover_district_summary_files(root_dir: Path) -> list[Path]:
    return sorted(root_dir.glob("Scen*/4_ModeChoice/**/DISTSML_Daily_AutoTransit.csv"))


def _discover_route_boarding_files(root_dir: Path) -> list[Path]:
    return sorted(
        root_dir.glob("Scen*/4_ModeChoice/**/**_transit_brding_summary_route.csv")
    )


def _discover_node_boarding_files(root_dir: Path) -> list[Path]:
    return sorted(
        root_dir.glob("Scen*/4_ModeChoice/**/**_transit_brding_summary_node.csv")
    )


def _discover_rider_link_files(root_dir: Path) -> list[Path]:
    all_files = sorted(
        root_dir.glob("Scen*/4_ModeChoice/**/**_transit_rider_summary_link.csv")
    )
    latest_by_scenario: dict[str, Path] = {}

    for file_path in all_files:
        scenario = _extract_scenario_from_path(file_path)
        prev = latest_by_scenario.get(scenario)
        if prev is None or file_path.stat().st_mtime > prev.stat().st_mtime:
            latest_by_scenario[scenario] = file_path

    return sorted(latest_by_scenario.values())


def _transit_link_shapefile_for_scenario(root_dir: Path, scenario: str) -> Path:
    return root_dir / scenario / "0_InputProcessing" / "Transit" / "Transit_Link.shp"


def _read_transit_link_geometry(shapefile_path: Path) -> pd.DataFrame:
    if not shapefile_path.exists():
        return pd.DataFrame()

    # Transit_Link is often stored in a projected CRS (no .prj sidecar in this workspace).
    # Convert to WGS84 so web maps receive valid lon/lat values.
    def _build_transformer() -> object | None:
        try:
            from pyproj import CRS, Transformer
        except Exception:
            return None

        prj_path = shapefile_path.with_suffix(".prj")
        source_crs = None
        if prj_path.exists():
            try:
                source_crs = CRS.from_wkt(prj_path.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                source_crs = None

        if source_crs is None:
            # Default for this model network when projection metadata is absent.
            source_crs = CRS.from_user_input("EPSG:26912")

        try:
            return Transformer.from_crs(source_crs, CRS.from_epsg(4326), always_xy=True)
        except Exception:
            return None

    reader = shapefile.Reader(str(shapefile_path))
    fields = [f[0] for f in reader.fields[1:]]
    rows: list[dict] = []
    transformer = _build_transformer()

    for sr in reader.iterShapeRecords():
        record = {fields[i]: sr.record[i] for i in range(len(fields))}
        link_id = str(record.get("LINKID", "")).strip()
        route_id = str(record.get("NAME", "")).strip()
        link_seq = _safe_float(record.get("LINKSEQ"))

        if not link_id or not route_id:
            continue
        if not sr.shape.points:
            continue

        raw_x = [float(pt[0]) for pt in sr.shape.points]
        raw_y = [float(pt[1]) for pt in sr.shape.points]

        looks_projected = (
            any(abs(v) > 180 for v in raw_x) or any(abs(v) > 90 for v in raw_y)
        )

        if looks_projected and transformer is not None:
            coords = [transformer.transform(x, y) for x, y in zip(raw_x, raw_y)]
            lons = [c[0] for c in coords]
            lats = [c[1] for c in coords]
        elif not looks_projected:
            lons = raw_x
            lats = raw_y
        else:
            # If projected coordinates cannot be transformed, skip to avoid map crashes.
            continue

        if not lons or not lats:
            continue
        if any(abs(v) > 180 for v in lons) or any(abs(v) > 90 for v in lats):
            continue

        rows.append(
            {
                "link_id": link_id,
                "route_id": route_id,
                "shape_link_seq": link_seq,
                "lons": lons,
                "lats": lats,
            }
        )

    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows)
    out = out.sort_values(["route_id", "link_id", "shape_link_seq"]).drop_duplicates(
        subset=["route_id", "link_id"],
        keep="first",
    )
    return out.reset_index(drop=True)


def _link_file_for_node_file(node_file: Path) -> Path:
    return Path(
        str(node_file).replace(
            "_transit_brding_summary_node.csv",
            "_transit_rider_summary_link.csv",
        )
    )


def parse_stop_activity_for_scenario(
    node_file: Path,
    link_file: Path,
) -> pd.DataFrame:
    scenario = _extract_scenario_from_path(node_file)
    if not node_file.exists() or not link_file.exists():
        return pd.DataFrame()

    node_df = pd.read_csv(node_file, low_memory=False)
    link_df = pd.read_csv(link_file, low_memory=False)
    if node_df.empty or link_df.empty:
        return pd.DataFrame()

    node_required = {
        "Purpose",
        "Period",
        "AccessMode",
        "Mode",
        "Name",
        "RouteDir",
        "Direction",
        "N",
        "Board",
        "Alight",
    }
    link_required = {
        "Purpose",
        "Period",
        "AccessMode",
        "Mode",
        "Name",
        "RouteDir",
        "Direction",
        "LinkSeq",
        "A",
        "B",
        "StopA",
        "StopB",
    }
    if not node_required.issubset(node_df.columns):
        return pd.DataFrame()
    if not link_required.issubset(link_df.columns):
        return pd.DataFrame()

    key_cols = [
        "Purpose",
        "Period",
        "AccessMode",
        "Mode",
        "Name",
        "RouteDir",
        "Direction",
    ]

    n = node_df.copy()
    for c in ["N", "Board", "Alight", "Mode", "RouteDir"]:
        n[c] = pd.to_numeric(n[c], errors="coerce")
    n = n.dropna(subset=["N"])
    n["node_id"] = n["N"].astype(int)
    n["boardings"] = pd.to_numeric(n["Board"], errors="coerce").fillna(0.0)
    n["alightings"] = pd.to_numeric(n["Alight"], errors="coerce").fillna(0.0)

    node_agg = (
        n.groupby(key_cols + ["node_id"], as_index=False)[["boardings", "alightings"]]
        .sum()
    )

    l = link_df.copy()
    for c in ["LinkSeq", "A", "B", "StopA", "StopB", "Mode", "RouteDir"]:
        l[c] = pd.to_numeric(l[c], errors="coerce")

    stop_a = l.loc[l["StopA"].fillna(0) > 0, key_cols + ["LinkSeq", "A"]].copy()
    stop_a["node_id"] = stop_a["A"].astype(int)
    stop_a["stop_seq"] = (stop_a["LinkSeq"] * 2).astype(int)

    stop_b = l.loc[l["StopB"].fillna(0) > 0, key_cols + ["LinkSeq", "B"]].copy()
    stop_b["node_id"] = stop_b["B"].astype(int)
    stop_b["stop_seq"] = (stop_b["LinkSeq"] * 2 + 1).astype(int)

    stop_nodes = pd.concat([stop_a, stop_b], ignore_index=True)
    if stop_nodes.empty:
        return pd.DataFrame()

    stop_nodes = (
        stop_nodes.groupby(key_cols + ["node_id"], as_index=False)["stop_seq"]
        .min()
    )

    merged = stop_nodes.merge(node_agg, on=key_cols + ["node_id"], how="left")
    merged["boardings"] = merged["boardings"].fillna(0.0)
    merged["alightings"] = merged["alightings"].fillna(0.0)

    merged["route_id"] = merged["Name"].astype(str).str.strip()
    merged["scenario"] = scenario
    merged["mode"] = merged["Mode"]
    merged["period"] = merged["Period"].astype(str).str.strip().str.lower()
    merged["access_mode"] = merged["AccessMode"].astype(str).str.strip().str.lower()
    merged["route_dir"] = merged["RouteDir"]
    merged["direction"] = merged["Direction"].astype(str).str.strip()
    merged["net_boardings"] = merged["boardings"] - merged["alightings"]

    out = merged[
        [
            "scenario",
            "route_id",
            "mode",
            "period",
            "access_mode",
            "route_dir",
            "direction",
            "stop_seq",
            "node_id",
            "boardings",
            "alightings",
            "net_boardings",
        ]
    ].copy()

    out = out.sort_values(
        [
            "scenario",
            "route_id",
            "route_dir",
            "direction",
            "period",
            "access_mode",
            "stop_seq",
        ]
    ).reset_index(drop=True)
    return out


def build_stop_activity_table(root_dir: Path) -> pd.DataFrame:
    root_dir = root_dir.resolve()
    rows: list[pd.DataFrame] = []

    for node_file in _discover_node_boarding_files(root_dir):
        # Skip temporary intermediate files.
        if node_file.name.lower().startswith("tmp_"):
            continue
        link_file = _link_file_for_node_file(node_file)
        scenario_df = parse_stop_activity_for_scenario(node_file, link_file)
        if not scenario_df.empty:
            rows.append(scenario_df)

    if not rows:
        return pd.DataFrame()

    return pd.concat(rows, ignore_index=True)


def parse_route_link_ridership(file_path: Path) -> pd.DataFrame:
    scenario = _extract_scenario_from_path(file_path)
    df = pd.read_csv(file_path, low_memory=False)
    if df.empty:
        return pd.DataFrame()

    required = {"LinkID", "Name", "LinkSeq", "Riders", "Period", "RouteDir"}
    if not required.issubset(df.columns):
        return pd.DataFrame()

    w = df.copy()
    w["link_id"] = w["LinkID"].astype(str).str.strip()
    w["route_id"] = w["Name"].astype(str).str.strip()
    w["period"] = w["Period"].astype(str).str.strip().str.lower()
    w["route_dir"] = pd.to_numeric(w["RouteDir"], errors="coerce")
    w["link_seq"] = pd.to_numeric(w["LinkSeq"], errors="coerce")
    w["riders"] = pd.to_numeric(w["Riders"], errors="coerce").fillna(0.0)
    if "Distance" in w.columns:
        w["distance"] = pd.to_numeric(w["Distance"], errors="coerce")
    else:
        w["distance"] = None

    out = (
        w.groupby(["route_id", "period", "route_dir", "link_id"], as_index=False)
        .agg({"riders": "sum", "link_seq": "min", "distance": "max"})
        .assign(scenario=scenario)
    )

    return out[
        [
            "scenario",
            "route_id",
            "period",
            "route_dir",
            "link_id",
            "link_seq",
            "riders",
            "distance",
        ]
    ]


def build_route_link_map_table(root_dir: Path, scenario: str | None = None) -> pd.DataFrame:
    root_dir = root_dir.resolve()
    scenario_filter = scenario.lower() if scenario else None
    merged_rows: list[pd.DataFrame] = []

    for link_file in _discover_rider_link_files(root_dir):
        if scenario_filter and _extract_scenario_from_path(link_file).lower() != scenario_filter:
            continue

        ridership = parse_route_link_ridership(link_file)
        if ridership.empty:
            continue

        ridership_scenario = str(ridership["scenario"].iloc[0])
        shp = _transit_link_shapefile_for_scenario(root_dir, ridership_scenario)
        geometry = _read_transit_link_geometry(shp)
        if geometry.empty:
            continue

        merged = ridership.merge(geometry, on=["route_id", "link_id"], how="inner")
        if not merged.empty:
            merged_rows.append(merged)

    if not merged_rows:
        return pd.DataFrame()

    out = pd.concat(merged_rows, ignore_index=True)
    out = out.sort_values(
        ["scenario", "route_id", "period", "route_dir", "link_seq", "shape_link_seq"]
    ).reset_index(drop=True)
    return out


def parse_route_boarding_summary(file_path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    scenario = _extract_scenario_from_path(file_path)
    df = pd.read_csv(file_path)
    if df.empty:
        return pd.DataFrame(), pd.DataFrame()

    expected_cols = {"Name", "Period", "TrainBusMiles", "Boardings"}
    if not expected_cols.issubset(df.columns):
        return pd.DataFrame(), pd.DataFrame()

    working = df.copy()
    working["route_id"] = working["Name"].astype(str).str.strip()
    working["route_name"] = working["route_id"]
    working["period"] = working["Period"].astype(str).str.strip().str.lower()
    working["boardings"] = pd.to_numeric(working["Boardings"], errors="coerce").fillna(0.0)
    working["revenue_miles"] = pd.to_numeric(
        working["TrainBusMiles"], errors="coerce"
    ).fillna(0.0)

    # Route totals for within-scenario and cross-scenario comparisons.
    route_totals = (
        working.groupby(["route_id", "route_name"], as_index=False)
        .agg(
            {
                "boardings": "sum",
                "revenue_miles": "sum",
            }
        )
        .assign(
            scenario=scenario,
            total_daily_ridership=lambda x: x["boardings"],
            source="transit_brding_summary_route",
        )
    )

    route_totals["boardings_per_mile"] = route_totals["boardings"] / route_totals[
        "revenue_miles"
    ]
    route_totals.loc[
        route_totals["revenue_miles"] == 0,
        "boardings_per_mile",
    ] = None

    route_totals = route_totals[
        [
            "scenario",
            "route_id",
            "route_name",
            "total_daily_ridership",
            "boardings",
            "revenue_miles",
            "boardings_per_mile",
            "source",
        ]
    ]

    scenario_summary = pd.DataFrame(
        [
            {
                "scenario": scenario,
                "total_daily_ridership": float(route_totals["boardings"].sum()),
                "source": "transit_brding_summary_route",
            }
        ]
    )

    return route_totals, scenario_summary


def build_metrics_tables(
    root_dir: Path,
    route_input_csv: Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    root_dir = root_dir.resolve()

    scenario_rows: list[dict] = []
    route_dfs: list[pd.DataFrame] = []

    route_boarding_files = _discover_route_boarding_files(root_dir)
    for file_path in route_boarding_files:
        route_df, scenario_df = parse_route_boarding_summary(file_path)
        if not route_df.empty:
            route_dfs.append(route_df)
        if not scenario_df.empty:
            scenario_rows.extend(scenario_df.to_dict(orient="records"))

    if route_dfs:
        route_metrics = pd.concat(route_dfs, ignore_index=True)
        route_metrics = route_metrics.sort_values(
            ["scenario", "route_id", "source"]
        ).reset_index(drop=True)

        scenario_summary = pd.DataFrame(scenario_rows)
        if not scenario_summary.empty:
            scenario_summary = scenario_summary.sort_values(
                ["scenario", "source"]
            ).reset_index(drop=True)

        return scenario_summary, route_metrics

    region_files = _discover_region_shares_files(root_dir)
    for file_path in region_files:
        parsed = parse_region_shares_daily(file_path)
        if parsed.scenario_total_ridership is not None:
            scenario_rows.append(
                {
                    "scenario": parsed.scenario,
                    "total_daily_ridership": parsed.scenario_total_ridership,
                    "source": "RegionShares_Daily",
                }
            )
        if parsed.route_rows:
            route_dfs.append(pd.DataFrame(parsed.route_rows))

    district_files = _discover_district_summary_files(root_dir)
    for file_path in district_files:
        route_df, scenario_total = parse_district_summary(file_path)
        if scenario_total is not None:
            scenario = _extract_scenario_from_path(file_path)
            scenario_rows.append(
                {
                    "scenario": scenario,
                    "total_daily_ridership": scenario_total,
                    "source": "DISTSML_Daily_AutoTransit",
                }
            )
        if not route_df.empty:
            route_dfs.append(route_df)

    manual_path = route_input_csv
    if not manual_path.is_absolute():
        manual_path = Path(__file__).resolve().parents[1] / manual_path

    manual_df = load_manual_route_metrics(manual_path)
    if not manual_df.empty:
        route_dfs.append(manual_df)

    scenario_summary = pd.DataFrame(scenario_rows)
    if not scenario_summary.empty:
        scenario_summary = scenario_summary.sort_values(
            ["scenario", "source"]
        ).reset_index(drop=True)

    route_metrics = pd.concat(route_dfs, ignore_index=True) if route_dfs else pd.DataFrame()
    if not route_metrics.empty:
        route_metrics["boardings_per_mile"] = (
            route_metrics["boardings"] / route_metrics["revenue_miles"]
        )
        route_metrics.loc[
            route_metrics["revenue_miles"].isna() | (route_metrics["revenue_miles"] == 0),
            "boardings_per_mile",
        ] = None

        route_metrics = route_metrics.sort_values(
            ["scenario", "route_id", "source"]
        ).reset_index(drop=True)

    return scenario_summary, route_metrics


def build_metrics_outputs(
    root_dir: Path,
    output_dir: Path,
    route_input_csv: Path,
) -> dict[str, Path]:
    scenario_summary, route_metrics = build_metrics_tables(root_dir, route_input_csv)
    stop_activity = build_stop_activity_table(root_dir)

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    scenario_file = output_dir / "scenario_summary.csv"
    route_file = output_dir / "route_metrics.csv"
    stop_file = output_dir / "stop_activity.csv"

    scenario_summary.to_csv(scenario_file, index=False)
    route_metrics.to_csv(route_file, index=False)
    stop_activity.to_csv(stop_file, index=False)

    return {
        "scenario_summary": scenario_file,
        "route_metrics": route_file,
        "stop_activity": stop_file,
    }
