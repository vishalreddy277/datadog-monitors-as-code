#!/usr/bin/env python3
"""
drift_detector.py

Compares Datadog monitors defined in Terraform state against what's
actually live in Datadog. Prints a diff and exits 1 if anything is
out of sync. Run this in CI after every deploy.

Usage:
    python drift_detector.py --env prod
    python drift_detector.py --env staging --fix  # auto-applies tf to fix
"""

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from typing import Optional

import requests


DATADOG_API_BASE = "https://api.datadoghq.com/api/v1"


@dataclass
class MonitorDiff:
    monitor_id: int
    name: str
    field: str
    terraform_value: str
    live_value: str


def get_dd_headers() -> dict:
    api_key = os.environ.get("DD_API_KEY")
    app_key = os.environ.get("DD_APP_KEY")

    if not api_key or not app_key:
        print("ERROR: DD_API_KEY and DD_APP_KEY must be set", file=sys.stderr)
        sys.exit(1)

    return {
        "DD-API-KEY": api_key,
        "DD-APPLICATION-KEY": app_key,
        "Content-Type": "application/json",
    }


def get_live_monitors(env: str) -> dict:
    """Fetch all monitors tagged with the given environment from Datadog."""
    headers = get_dd_headers()
    resp = requests.get(
        f"{DATADOG_API_BASE}/monitor",
        headers=headers,
        params={"tags": f"env:{env},managed-by:terraform"},
        timeout=30,
    )
    resp.raise_for_status()

    monitors = {}
    for m in resp.json():
        monitors[m["id"]] = m

    return monitors


def get_terraform_state(env: str) -> dict:
    """Pull monitor definitions from Terraform state."""
    result = subprocess.run(
        ["terraform", "show", "-json"],
        capture_output=True,
        text=True,
        cwd=f"../terraform",
    )

    if result.returncode != 0:
        print(f"terraform show failed: {result.stderr}", file=sys.stderr)
        sys.exit(1)

    state = json.loads(result.stdout)
    monitors = {}

    try:
        resources = state["values"]["root_module"]["resources"]
    except KeyError:
        return monitors

    for resource in resources:
        if resource["type"] != "datadog_monitor":
            continue
        attrs = resource["values"]
        monitor_id = attrs.get("id")
        if monitor_id:
            monitors[int(monitor_id)] = attrs

    return monitors


def compare_monitors(tf_monitors: dict, live_monitors: dict) -> list[MonitorDiff]:
    """Find fields that differ between Terraform state and live Datadog."""
    diffs = []
    fields_to_check = ["query", "message", "name"]

    for monitor_id, tf_monitor in tf_monitors.items():
        if monitor_id not in live_monitors:
            print(f"  WARNING: Monitor {monitor_id} ({tf_monitor.get('name')}) not found in Datadog")
            continue

        live_monitor = live_monitors[monitor_id]

        for field in fields_to_check:
            tf_val = str(tf_monitor.get(field, "")).strip()
            live_val = str(live_monitor.get(field, "")).strip()

            if tf_val != live_val:
                diffs.append(MonitorDiff(
                    monitor_id=monitor_id,
                    name=tf_monitor.get("name", "unknown"),
                    field=field,
                    terraform_value=tf_val,
                    live_value=live_val,
                ))

        # Check thresholds separately since they're nested
        tf_thresholds = tf_monitor.get("monitor_thresholds", [{}])
        tf_thresh = tf_thresholds[0] if tf_thresholds else {}
        live_thresh = live_monitor.get("options", {}).get("thresholds", {})

        tf_critical = tf_thresh.get("critical")
        live_critical = live_thresh.get("critical")

        if tf_critical and live_critical and float(tf_critical) != float(live_critical):
            diffs.append(MonitorDiff(
                monitor_id=monitor_id,
                name=tf_monitor.get("name", "unknown"),
                field="threshold.critical",
                terraform_value=str(tf_critical),
                live_value=str(live_critical),
            ))

    return diffs


def print_diffs(diffs: list[MonitorDiff]) -> None:
    print(f"\n{'='*60}")
    print(f"  DRIFT DETECTED: {len(diffs)} difference(s) found")
    print(f"{'='*60}\n")

    for diff in diffs:
        print(f"  Monitor: {diff.name} (ID: {diff.monitor_id})")
        print(f"  Field:   {diff.field}")
        print(f"  Terraform: {diff.terraform_value[:100]}")
        print(f"  Live DD:   {diff.live_value[:100]}")
        print()


def main():
    parser = argparse.ArgumentParser(description="Detect Datadog monitor drift")
    parser.add_argument("--env", required=True, help="Environment (dev/staging/prod)")
    parser.add_argument("--fix", action="store_true", help="Run terraform apply to fix drift")
    args = parser.parse_args()

    print(f"Checking Datadog monitor drift for env: {args.env}")

    print("  Fetching live monitors from Datadog...")
    live_monitors = get_live_monitors(args.env)
    print(f"  Found {len(live_monitors)} live monitors")

    print("  Reading Terraform state...")
    tf_monitors = get_terraform_state(args.env)
    print(f"  Found {len(tf_monitors)} monitors in state")

    print("  Comparing...")
    diffs = compare_monitors(tf_monitors, live_monitors)

    if not diffs:
        print("\n  ✓ No drift detected. Terraform state matches Datadog.")
        sys.exit(0)

    print_diffs(diffs)

    if args.fix:
        print("  Running terraform apply to fix drift...")
        result = subprocess.run(
            ["terraform", "apply", "-auto-approve"],
            cwd="../terraform",
        )
        sys.exit(result.returncode)

    sys.exit(1)


if __name__ == "__main__":
    main()
