from __future__ import annotations

import argparse
from pathlib import Path

from process_metrics.pipeline import build_metrics_outputs, build_route_link_map_table


def parse_args() -> argparse.Namespace:
    script_dir = Path(__file__).resolve().parent
    default_root = script_dir.parent
    default_output = script_dir / "output"
    default_route_input = script_dir / "input" / "route_metrics.csv"

    parser = argparse.ArgumentParser(
        description="Build transit scenario comparison metric tables."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=default_root,
        help="Root folder that contains Scen1..ScenN and ProcessMetrics.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=default_output,
        help="Output folder for generated CSV files.",
    )
    parser.add_argument(
        "--route-input",
        type=Path,
        default=default_route_input,
        help="Optional manual route-level metrics CSV.",
    )
    parser.add_argument(
        "--include-route-map",
        action="store_true",
        help="Also export route_link_map.csv for cloud-friendly map loading.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    outputs = build_metrics_outputs(
        root_dir=args.root,
        output_dir=args.output,
        route_input_csv=args.route_input,
    )

    if args.include_route_map:
        route_map = build_route_link_map_table(args.root)
        route_map_file = args.output.resolve() / "route_link_map.csv"
        route_map.to_csv(route_map_file, index=False)
        outputs["route_link_map"] = route_map_file

    print("Generated files:")
    for key, file_path in outputs.items():
        print(f"- {key}: {file_path}")


if __name__ == "__main__":
    main()
