from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.osm.access_policy import RoadRules
from scripts.osm.network_validation import validate_network
from scripts.osm.osm_filter import FilterResult, OSMFilterError, filter_osm


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "scripts/osm/islamabad-pipeline.toml"
DEFAULT_INPUT = ROOT / "data/osm/extracts/islamabad-initial.osm.pbf"
DEFAULT_OUTPUT = ROOT / "data/generated/islamabad"
TYPE_MAP = ROOT / "scripts/osm/islamabad-car.typ.xml"
_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    config = _load_config(args.config)
    rules = config["rules"]
    sumo_home = Path(
        args.sumo_home or os.environ.get("SUMO_HOME", "/usr/share/sumo")
    ).resolve()
    input_path = args.input.resolve()
    output_dir = args.output_dir.resolve()
    bbox = _parse_bbox(args.bbox) if args.bbox else None
    if not input_path.is_file():
        raise FileNotFoundError(f"OSM input file does not exist: {input_path}")
    output_dir.mkdir(parents=True, exist_ok=True)

    names = {
        "passenger_osm": "islamabad-passenger.osm.pbf",
        "bus_osm": "islamabad-bus-only.osm.pbf",
        "network": "islamabad-passenger.net.xml",
        "config": "islamabad-passenger.sumocfg",
        "report": "generation-report.json",
    }
    if args.validation_report:
        names["validation_report"] = "validation-report.json"
    outputs = {key: output_dir / name for key, name in names.items()}
    existing = [str(path) for path in outputs.values() if path.exists()]
    if existing and not args.overwrite:
        raise FileExistsError(
            "generated output already exists; choose a different --output-dir "
            "or pass --overwrite: " + ", ".join(existing)
        )

    osmium_binary = shutil.which("osmium")
    if osmium_binary is None:
        raise RuntimeError("osmium-tool is required; install osmium-tool first")
    netconvert_binary = _tool("netconvert", sumo_home)
    _tool("sumo", sumo_home)
    _tool("duarouter", sumo_home)

    source_hash = _sha256(input_path)
    warnings: list[str] = []
    with tempfile.TemporaryDirectory(
        prefix=".aura-osm-build-", dir=output_dir
    ) as temporary:
        temp_dir = Path(temporary)
        effective_input = input_path
        if bbox:
            clipped_input = temp_dir / "bounded-input.osm.pbf"
            command = [
                osmium_binary,
                "extract",
                "--bbox",
                ",".join(str(value) for value in bbox),
                "--strategy",
                "complete_ways",
                "--output",
                str(clipped_input),
                str(input_path),
            ]
            _run_checked(command, "osmium extract")
            effective_input = clipped_input

        passenger_osm = temp_dir / names["passenger_osm"]
        bus_osm = temp_dir / names["bus_osm"]
        filtered = filter_osm(
            effective_input,
            passenger_osm,
            bus_osm,
            rules,
        )
        passenger_xml = temp_dir / "islamabad-passenger.osm"
        osmium_xml_command = [
            osmium_binary,
            "cat",
            "--output-format",
            "osm",
            "--output",
            str(passenger_xml),
            str(passenger_osm),
        ]
        _run_checked(osmium_xml_command, "osmium PBF-to-OSM-XML conversion")
        network_file = temp_dir / names["network"]
        sumo_config = temp_dir / names["config"]
        netconvert_command = _build_netconvert_command(
            netconvert_binary,
            passenger_xml,
            network_file,
            config,
            bbox,
        )
        netconvert_result = _run_checked(netconvert_command, "netconvert")
        warnings.extend(_warning_lines(netconvert_result.stdout + netconvert_result.stderr))
        _write_sumo_config(sumo_config, network_file.name)

        validation = validate_network(
            network_file,
            sumo_config,
            temp_dir,
            sumo_home,
            excluded_way_ids=filtered.excluded_way_ids,
            bus_way_ids=filtered.selected_way_ids["bus"],
            oneway_ways=filtered.oneway_ways,
            turn_restrictions=filtered.turn_restrictions["passenger"],
            expected_projection=config["projection"],
            minimum_route_separation_m=config["minimum_route_separation_m"],
            bounds_wgs84=bbox,
        )
        warnings.extend(validation["warnings"])
        report = _generation_report(
            input_path,
            effective_input,
            source_hash,
            output_dir,
            outputs,
            passenger_osm,
            bus_osm,
            network_file,
            sumo_config,
            filtered,
            config,
            netconvert_command,
            osmium_xml_command,
            netconvert_result,
            validation,
            warnings,
            bbox,
        )
        validation_report_path = None
        if args.validation_report:
            validation_report_path = temp_dir / names["validation_report"]
            validation_report_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "generated_at": report["generated_at"],
                        "source": report["source"],
                        "validation": validation,
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            report["outputs"]["files"]["validation_report"] = {
                "path": str(outputs["validation_report"].relative_to(ROOT))
                if outputs["validation_report"].is_relative_to(ROOT)
                else str(outputs["validation_report"]),
                "bytes": validation_report_path.stat().st_size,
            }
        report_path = temp_dir / names["report"]
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if _sha256(input_path) != source_hash:
            raise RuntimeError("source OSM input changed during preprocessing")
        artifacts = [
            ("passenger_osm", passenger_osm),
            ("bus_osm", bus_osm),
            ("network", network_file),
            ("config", sumo_config),
            ("report", report_path),
        ]
        if validation_report_path is not None:
            artifacts.append(("validation_report", validation_report_path))
        for key, source in artifacts:
            os.replace(source, outputs[key])

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if validation["passed"] else 2


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Filter the supplied Islamabad OSM extract and build a SUMO passenger-car network."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--sumo-home", type=Path)
    parser.add_argument(
        "--bbox",
        help="optional WGS84 west,south,east,north bounds; defaults to the whole input extract",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace only the named generated output files",
    )
    parser.add_argument(
        "--validation-report",
        action="store_true",
        help="write validation results to a separate validation-report.json",
    )
    return parser.parse_args(argv)


def _load_config(config_path: Path) -> dict[str, Any]:
    values = tomllib.loads(config_path.read_text(encoding="utf-8"))
    selection = values["selection"]
    network = values["network"]

    def string_set(key: str) -> frozenset[str]:
        items = selection[key]
        if not isinstance(items, list) or not all(
            isinstance(item, str) and item for item in items
        ):
            raise ValueError(f"selection.{key} must be an array of non-empty strings")
        return frozenset(items)

    separation = network.get("minimum_route_separation_m", 1000.0)
    if isinstance(separation, bool) or not isinstance(separation, (int, float)) or separation <= 0:
        raise ValueError("network.minimum_route_separation_m must be positive")
    projection = network.get("projection")
    if not isinstance(projection, str) or not projection:
        raise ValueError("network.projection must be a non-empty projection string")
    return {
        "rules": RoadRules(
            passenger_highways=string_set("passenger_highways"),
            bus_only_highways=string_set("bus_only_highways"),
            excluded_service_subtypes=string_set("excluded_service_subtypes"),
            bus_only_service_subtypes=string_set("bus_only_service_subtypes"),
        ),
        "projection": projection,
        "left_hand_traffic": bool(network.get("left_hand_traffic", False)),
        "minimum_route_separation_m": float(separation),
    }


def _parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = value.split(",")
    if len(parts) != 4 or not all(_NUMBER.fullmatch(part.strip()) for part in parts):
        raise ValueError("bbox must be four decimal values: west,south,east,north")
    west, south, east, north = (float(part) for part in parts)
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("bbox coordinates are outside WGS84 bounds or not ordered")
    return west, south, east, north


def _build_netconvert_command(
    netconvert_binary: str,
    passenger_xml: Path,
    network_file: Path,
    config: dict[str, Any],
    bbox: tuple[float, float, float, float] | None,
) -> list[str]:
    command = [
        netconvert_binary,
        "--osm-files",
        str(passenger_xml),
        "--type-files",
        str(TYPE_MAP),
        "--output-file",
        str(network_file),
        "--proj",
        config["projection"],
        "--osm.all-attributes",
        "--osm.lane-access",
    ]
    if bbox:
        command.extend(
            [
                "--keep-edges.in-geo-boundary",
                ",".join(str(value) for value in bbox),
            ]
        )
    if config["left_hand_traffic"]:
        command.append("--lefthand")
    return command


def _tool(name: str, sumo_home: Path) -> str:
    candidates = (sumo_home / "bin" / name, sumo_home / name)
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    binary = shutil.which(name)
    if binary is None:
        raise RuntimeError(f"required SUMO tool '{name}' is not installed")
    return binary


def _run_checked(command: list[str], label: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        details = (result.stdout + result.stderr).strip()
        raise RuntimeError(
            f"{label} exited with status {result.returncode}:\n{details}"
        )
    return result


def _write_sumo_config(path: Path, network_name: str) -> None:
    root = ET.Element("configuration")
    input_element = ET.SubElement(root, "input")
    ET.SubElement(input_element, "net-file", {"value": network_name})
    ET.SubElement(
        ET.SubElement(root, "time"),
        "begin",
        {"value": "0"},
    )
    ET.SubElement(root.find("time"), "end", {"value": "3600"})
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def _generation_report(
    input_path: Path,
    effective_input: Path,
    source_hash: str,
    output_dir: Path,
    outputs: dict[str, Path],
    passenger_osm: Path,
    bus_osm: Path,
    network_file: Path,
    sumo_config: Path,
    filtered: FilterResult,
    config: dict[str, Any],
    netconvert_command: list[str],
    osmium_xml_command: list[str],
    netconvert_result: subprocess.CompletedProcess[str],
    validation: dict[str, Any],
    warnings: list[str],
    requested_bbox: tuple[float, float, float, float] | None,
) -> dict[str, Any]:
    output_counts = {
        "passenger": {
            "nodes": len(filtered.selected_node_ids["passenger"]),
            "ways": len(filtered.selected_way_ids["passenger"]),
            "restriction_relations": len(
                filtered.selected_relation_ids["passenger"]
            ),
            "highway_ways_by_category": dict(
                sorted(filtered.selected_highway_counts["passenger"].items())
            ),
        },
        "bus_only": {
            "nodes": len(filtered.selected_node_ids["bus"]),
            "ways": len(filtered.selected_way_ids["bus"]),
            "restriction_relations": len(filtered.selected_relation_ids["bus"]),
            "highway_ways_by_category": dict(
                sorted(filtered.selected_highway_counts["bus"].items())
            ),
        },
    }
    excluded_reasons = {
        reason: dict(sorted(counts.items()))
        for reason, counts in sorted(
            filtered.excluded_by_reason_and_highway.items()
        )
    }
    output_files = {
        key: {
            "path": str(path.relative_to(ROOT))
            if path.is_relative_to(ROOT)
            else str(path),
            "bytes": source.stat().st_size,
        }
        for key, path, source in (
            ("passenger_osm", outputs["passenger_osm"], passenger_osm),
            ("bus_only_osm", outputs["bus_osm"], bus_osm),
            ("sumo_network", outputs["network"], network_file),
            ("sumo_config", outputs["config"], sumo_config),
        )
    }
    output_files["generation_report"] = {
        "path": str(outputs["report"].relative_to(ROOT))
        if outputs["report"].is_relative_to(ROOT)
        else str(outputs["report"])
    }
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "input_file": str(input_path.relative_to(ROOT))
            if input_path.is_relative_to(ROOT)
            else str(input_path),
            "effective_input_file": str(effective_input.relative_to(ROOT))
            if effective_input.is_relative_to(ROOT)
            else str(effective_input),
            "sha256": source_hash,
            "object_counts": dict(sorted(filtered.object_counts.items())),
            "geographic_bounds_wgs84": filtered.bounds,
            "requested_bounds_wgs84": (
                {
                    "west": requested_bbox[0],
                    "south": requested_bbox[1],
                    "east": requested_bbox[2],
                    "north": requested_bbox[3],
                }
                if requested_bbox
                else None
            ),
        },
        "selection": {
            "passenger_highways": sorted(config["rules"].passenger_highways),
            "bus_only_highways": sorted(config["rules"].bus_only_highways),
            "excluded_service_subtypes": sorted(
                config["rules"].excluded_service_subtypes
            ),
            "bus_only_service_subtypes": sorted(
                config["rules"].bus_only_service_subtypes
            ),
            "passenger_access_precedence": [
                "access",
                "vehicle",
                "motor_vehicle",
                "motorcar",
            ],
            "passenger_access_allowed_values": [
                "yes",
                "permissive",
                "designated",
            ],
            "passenger_access_restrictions": {
                "no_private_permit": "excluded",
                "destination": "excluded from ordinary through routing",
                "conditional": "entire way excluded pending explicit time-rule support",
                "unknown_value": "excluded",
            },
            "unconditional_access_defaults": (
                "eligible configured road classes are included unless an explicit "
                "restriction is present; public service roads are retained"
            ),
            "conditional_access_keys_excluded": dict(
                sorted(filtered.conditional_access_keys.items())
            ),
            "decision_counts_by_reason": dict(
                sorted(filtered.decision_counts.items())
            ),
            "input_highway_way_counts": dict(
                sorted(filtered.highway_counts.items())
            ),
            "excluded_highway_way_counts": dict(
                sorted(filtered.excluded_highway_counts.items())
            ),
            "excluded_way_counts_by_reason_and_highway": excluded_reasons,
            "source_metadata_tags_on_passenger_roads": dict(
                sorted(filtered.metadata_counts.items())
            ),
            "turn_restrictions": {
                "input_relation_count": filtered.restriction_relations_in_input,
                "retained_passenger_count": len(
                    filtered.selected_relation_ids["passenger"]
                ),
                "retained_bus_count": len(filtered.selected_relation_ids["bus"]),
                "excluded": dict(
                    sorted(filtered.restriction_relations_excluded.items())
                ),
                "passenger_relations": filtered.turn_restrictions["passenger"],
            },
            "osm_traffic_signal_node_count": filtered.traffic_signal_nodes,
        },
        "outputs": {
            "road_counts": output_counts,
            "files": output_files,
        },
        "network_build": {
            "osmium_xml_conversion_command": osmium_xml_command,
            "netconvert_command": netconvert_command,
            "netconvert_exit_code": netconvert_result.returncode,
            "netconvert_warnings": _warning_lines(
                netconvert_result.stdout + netconvert_result.stderr
            ),
            "coordinate_system": {
                "requested_projection": config["projection"],
                "requested_crs": "WGS84 / UTM zone 43N (EPSG:32643)",
                "actual_projection": validation["projection_validation"]["actual"],
                "network_location_metadata": validation["network"][
                    "location_metadata"
                ],
                "projection_validated": validation["projection_validation"][
                    "passed"
                ],
                "left_hand_traffic": config["left_hand_traffic"],
            },
            "geographic_edge_boundary_wgs84": (
                {
                    "west": requested_bbox[0],
                    "south": requested_bbox[1],
                    "east": requested_bbox[2],
                    "north": requested_bbox[3],
                }
                if requested_bbox
                else None
            ),
        },
        "validation": validation,
        "warnings": sorted(set(warnings)),
        "known_limitations": [
            "Conditional passenger access rules are conservatively excluded, not evaluated by time.",
            "A selected conditional turn restriction stops generation because SUMO 1.18 cannot encode its time condition safely.",
            "Destination-only and permit-only roads are not available to ordinary passenger routes.",
            "Bus-only roads are preserved in a separate OSM PBF; no bus SUMO network is generated.",
            "OSM lane, speed, direction, name, and turn-restriction attributes are only as complete as the source mapping.",
            "Type-map speeds and lane counts are documented estimates used only when OSM provides no value.",
        ],
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _warning_lines(output: str) -> list[str]:
    return [
        line.strip()
        for line in output.splitlines()
        if re.search(r"\b(warning|error)\b", line, re.IGNORECASE)
    ]


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, FileExistsError, OSMFilterError, RuntimeError, ValueError) as error:
        print(f"OSM-to-SUMO pipeline failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
