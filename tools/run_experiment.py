import argparse
import csv
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_LABEL = "app=cloud-app"
DEPLOYMENT = "cloud-app"
HPA = "cloud-app-hpa"


def kubectl(*args, timeout=10):
    try:
        out = subprocess.run(
            ["kubectl", *args], capture_output=True, text=True, timeout=timeout
        )
        return out.stdout if out.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def parse_mebibytes(value: str) -> float:
    value = value.strip()
    units = {"Ki": 1 / 1024, "Mi": 1, "Gi": 1024}
    for unit, factor in units.items():
        if value.endswith(unit):
            return float(value[:-2]) * factor
    try:
        return float(value) / (1024 * 1024)
    except ValueError:
        return 0.0


def parse_millicores(value: str) -> float:
    value = value.strip()
    if value.endswith("m"):
        return float(value[:-1])
    if value.endswith("n"):
        return float(value[:-1]) / 1_000_000
    try:
        return float(value) * 1000
    except ValueError:
        return 0.0


def sample_cluster():
    row = {"ready_replicas": "", "hpa_desired_replicas": "", "hpa_cpu_percent": "",
           "pods_cpu_millicores": "", "pod_count_metrics": "",
           "pods_memory_mib": "", "max_pod_memory_mib": ""}

    dep = kubectl("get", "deployment", DEPLOYMENT, "-o", "json")
    if dep:
        status = json.loads(dep).get("status", {})
        row["ready_replicas"] = status.get("readyReplicas", 0)

    hpa = kubectl("get", "hpa", HPA, "-o", "json")
    if hpa:
        status = json.loads(hpa).get("status", {})
        row["hpa_desired_replicas"] = status.get("desiredReplicas", "")
        for metric in status.get("currentMetrics", []) or []:
            current = metric.get("resource", {}).get("current", {})
            if "averageUtilization" in current:
                row["hpa_cpu_percent"] = current["averageUtilization"]

    top = kubectl("top", "pods", "-l", APP_LABEL, "--no-headers")
    if top.strip():
        lines = [line.split() for line in top.strip().splitlines() if line.strip()]
        row["pods_cpu_millicores"] = round(sum(parse_millicores(l[1]) for l in lines if len(l) >= 2), 1)
        row["pod_count_metrics"] = len(lines)
        mems = [parse_mebibytes(l[2]) for l in lines if len(l) >= 3]
        if mems:
            row["pods_memory_mib"] = round(sum(mems), 1)
            row["max_pod_memory_mib"] = round(max(mems), 1)
    return row


def monitor(path: Path, start: float, stop: threading.Event, interval: float):
    fields = ["elapsed_s", "ready_replicas", "hpa_desired_replicas", "hpa_cpu_percent",
              "pods_cpu_millicores", "pod_count_metrics", "pods_memory_mib", "max_pod_memory_mib"]
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        while not stop.is_set():
            t0 = time.time()
            row = sample_cluster()
            row["elapsed_s"] = round(t0 - start, 1)
            writer.writerow(row)
            f.flush()
            stop.wait(max(0.0, interval - (time.time() - t0)))


def main():
    parser = argparse.ArgumentParser(description="Run one load test experiment")
    parser.add_argument("--name", required=True, help="experiment name, e.g. A_fixed_1")
    parser.add_argument("--host", required=True, help="service URL from 'minikube service cloud-app-svc --url'")
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between cluster samples")
    args = parser.parse_args()

    out_dir = ROOT / "results" / args.name
    out_dir.mkdir(parents=True, exist_ok=True)

    if not kubectl("version", "--client"):
        print("kubectl not found, cluster.csv will be empty")

    stop = threading.Event()
    start = time.time()
    thread = threading.Thread(target=monitor, args=(out_dir / "cluster.csv", start, stop, args.interval), daemon=True)
    thread.start()

    cmd = [
        sys.executable, "-m", "locust",
        "-f", str(ROOT / "loadtest" / "locustfile.py"),
        "--headless",
        "--host", args.host,
        "--csv", str(out_dir / "locust"),
        "--html", str(out_dir / "locust_report.html"),
        "--only-summary",
    ]
    print(f"Running {args.name} against {args.host} (about 11 min)\n")
    try:
        subprocess.run(cmd, cwd=ROOT / "loadtest")
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        time.sleep(args.interval * 2)
        stop.set()
        thread.join(timeout=15)

    with (out_dir / "run_info.json").open("w") as f:
        json.dump({"name": args.name, "host": args.host, "start_unix": start,
                   "duration_s": round(time.time() - start, 1)}, f, indent=2)
    print(f"\nDone, results in {out_dir}")


if __name__ == "__main__":
    main()
