"""Command-line interface for preflight, smoke generation and validation."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

from . import __version__
from .config import ConfigurationError, load_config, preflight, require_valid
from .generator import DatasetGenerator, GenerationError
from .schema import TABLES
from .storage import connect, export_csvs, export_hidden, initialize, insert_rows, set_metadata, write_json
from .validation import validate_database


def _add_run_arguments(parser):
    parser.add_argument("--config", required=True, type=Path, help="YAML configuration path")
    parser.add_argument("--shipments", required=True, type=int, help="authorized base shipment count")
    parser.add_argument("--seed", required=True, type=int, help="authorized deterministic seed")


def build_parser():
    parser = argparse.ArgumentParser(prog="arve", description="ARVE WP1 generator and integrity checker")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("preflight", help="check configuration without creating output")
    _add_run_arguments(check)

    generate = commands.add_parser("generate", help="generate an authorized smoke dataset atomically")
    _add_run_arguments(generate)
    generate.add_argument("--output", required=True, type=Path, help="new output directory")

    validate = commands.add_parser("validate", help="independently validate a SQLite master and CSV exports")
    _add_run_arguments(validate)
    validate.add_argument("--database", required=True, type=Path, help="SQLite master path")
    validate.add_argument("--exports", required=True, type=Path, help="visible CSV directory containing hidden/")
    return parser


def _print_findings(findings):
    for finding in findings:
        print(f"{finding['path']}: {finding['message']}", file=sys.stderr)


def _load_valid(args):
    document = load_config(args.config)
    return require_valid(document, args.shipments, args.seed)


def _preflight(args):
    document = load_config(args.config)
    findings = preflight(document, args.shipments, args.seed)
    if findings:
        _print_findings([finding.as_dict() for finding in findings])
        return 2
    print(f"preflight: ok ({args.shipments} shipments, seed {args.seed})")
    return 0


def _generate(args):
    config = _load_valid(args)
    output = args.output
    if output.exists():
        raise FileExistsError(f"output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    config_hash = sha256(args.config.read_bytes()).hexdigest()

    with tempfile.TemporaryDirectory(prefix=f".{output.name}.", dir=output.parent) as temporary:
        staging = Path(temporary) / "dataset"
        staging.mkdir()
        database = staging / "master.sqlite3"
        exports = staging / "csv"
        rows, report = DatasetGenerator(config).build()
        connection = connect(database)
        try:
            initialize(connection)
            for table in TABLES:
                insert_rows(connection, table, rows[table])
            set_metadata(connection, {
                "generator_version": __version__,
                "config_sha256": config_hash,
                "base_shipments": config.shipments,
                "seed": config.seed,
                "expected_submissions": report["submissions"],
                "synthetic_seed": report["synthetic"]["seed"],
                "synthetic_fraction_per_type": report["synthetic"]["clean_fraction_per_type"],
                "minor_unit_policy": config.data["mutations"]["minor_unit_policy"],
            })
            connection.commit()
            export_csvs(connection, exports)
            export_hidden(connection, exports / "hidden")
        finally:
            connection.close()

        validation = validate_database(config, database, exports)
        if not validation["ok"]:
            raise GenerationError("generated dataset failed independent validation: " + json.dumps(validation["findings"][:10]))
        report["integrity_validation"] = validation
        report["config_sha256"] = config_hash
        write_json(staging / "run_report.json", report)
        staging.replace(output)

    print(json.dumps({
        "output": str(output),
        "shipments": report["base_shipments"],
        "submissions": report["submissions"],
        "clean": report["clean"],
        "altered": report["altered"],
        "duplicates": report["duplicates"],
        "integrity_ok": validation["ok"],
    }, sort_keys=True))
    return 0


def _validate(args):
    config = _load_valid(args)
    result = validate_database(config, args.database, args.exports)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "preflight":
            return _preflight(args)
        if args.command == "generate":
            return _generate(args)
        return _validate(args)
    except ConfigurationError as exc:
        _print_findings([finding.as_dict() for finding in exc.findings])
        return 2
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FileExistsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (GenerationError, OSError, sqlite3.Error, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
