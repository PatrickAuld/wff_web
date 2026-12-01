"""Interpolate native frame-time measurements across revisions of one workload."""
import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

from native_performance import inspect_face

FEATURES = ("millisecondExpressionCount", "xmlBytes", "decodedPngRgbaBytes", "declaredLayerRgbaBytes")
CONDITIONS = ("serial", "model", "buildFingerprint", "rendererProcess", "package", "layerFilter",
              "mode", "scenario", "spool", "refreshHz", "requestedDurationSeconds", "analysisSecondWindow")


def interpolate(points, x):
    if x in points:
        return points[x]
    left = max(k for k in points if k < x)
    right = min(k for k in points if k > x)
    return points[left] + (x - left) * (points[right] - points[left]) / (right - left)


def estimate(target, records, feature):
    samples, versions, traces = defaultdict(list), {}, set()
    conditions = None
    budgets = []
    for report, inventory in records:
        if inventory.get("inventoryVersion") != target.get("inventoryVersion") or inventory.get("faceFamily") != target["faceFamily"]:
            raise ValueError("Calibration requires matching face directory names and inventory versions")
        c = report["capture"]
        if (report.get("kind") != "wear-os-native-performance" or not report.get("validForComparison")
                or c.get("isEmulator") is not False or not c.get("artifactsReviewed") or not c.get("installedXmlVerified")):
            raise ValueError("Calibration requires reviewed physical-device reports")
        key = {k: c[k] for k in CONDITIONS}
        if conditions is not None and conditions != key:
            raise ValueError("Calibration mixes devices, builds, packages or scenarios")
        conditions = key
        digest = c["faceSha256"]
        trace = report["traceSha256"]
        if not trace or trace in traces or inventory["faceSha256"] != digest:
            raise ValueError("Duplicate trace or mismatched source inventory")
        traces.add(trace)
        cost = inventory[feature]
        if digest in versions and cost != versions[digest]:
            raise ValueError("Inventory disagrees within the same revision")
        versions[digest] = cost
        duration = report["frames"]["frameDurationP95Ms"]
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid frame timing")
        budget = report["frames"]["expectedBudgetMedianMs"]
        if not math.isfinite(budget) or budget <= 0:
            raise ValueError("Missing measured frame budget")
        budgets.append(budget)
        samples[digest].append(duration)
    if not samples or min(map(len, samples.values())) < 3:
        raise ValueError("Collect at least three independent traces per revision")
    if max(budgets) / min(budgets) > 1.05:
        raise ValueError("Incompatible measured frame budgets")
    measured = {k: statistics.median(v) for k, v in samples.items()}
    if target["faceSha256"] in samples:
        runs = samples[target["faceSha256"]]
        return {"kind": "repeat-measurement", "conditions": conditions, "medianP95Ms": statistics.median(runs),
                "observedP95RangeMs": [min(runs), max(runs)], "runs": len(runs)}
    if len(set(versions.values())) < 4:
        raise ValueError("Interpolation requires four distinct calibration costs")
    grouped = defaultdict(list)
    for digest, cost in versions.items():
        grouped[cost].append(measured[digest])
    points = {k: statistics.median(v) for k, v in grouped.items()}
    costs = sorted(points)
    x = target[feature]
    if not costs[0] <= x <= costs[-1]:
        raise ValueError("Target falls outside the calibrated workload range")
    errors = []
    for cost in costs[1:-1]:
        held_out = {k: v for k, v in points.items() if k != cost}
        prediction = interpolate(held_out, cost)
        errors.extend(abs(prediction - actual) for actual in grouped[cost])
    return {"kind": "interpolated-native-estimate", "conditions": conditions, "feature": feature,
            "targetCost": x, "calibrationCosts": costs, "calibrationRevisions": len(versions),
            "estimatedP95Ms": interpolate(points, x), "heldOutMedianAbsoluteErrorMs": statistics.median(errors),
            "heldOutWorstAbsoluteErrorMs": max(errors), "heldOutRevisions": len(errors),
            "limitations": "One-dimensional interpolation for revisions of the same face and scenario. A change in rendering strategy can invalidate the relationship."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("face", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--feature", choices=FEATURES, default=FEATURES[0])
    args = parser.parse_args()
    try:
        records = [(json.loads((path / "report.json").read_text()),
                    json.loads((path / "static-costs.json").read_text())) for path in args.runs]
        print(json.dumps(estimate(inspect_face(args.face), records, args.feature), indent=2, allow_nan=False))
    except (KeyError, ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
