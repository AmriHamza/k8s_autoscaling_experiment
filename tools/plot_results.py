import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
FIGURES = RESULTS / "figures"
sys.path.insert(0, str(ROOT / "loadtest"))
from stages import stage_bounds

KNOWN_RUNS = {
    "A_fixed_1": ("Fixed, 1 pod (no scaling)", "#257de0"),
    "B_hpa": ("HPA autoscaling, 1 to 6 pods", "#f47230"),
    "C_fixed_6": ("Fixed, 6 pods (over provisioned)", "#00b894"),
}
EXTRA_COLOURS = ["#f2a600", "#ee7fac", "#008a17"]
TEXT = "#1f1f1f"
TEXT_2 = "#6b6b6b"
GRID = "#e6e6e6"
LOAD_GREY = "#8a8a8a"

plt.rcParams.update({
    "font.size": 10,
    "axes.edgecolor": GRID,
    "axes.labelcolor": TEXT_2,
    "axes.titlecolor": TEXT,
    "xtick.color": TEXT_2,
    "ytick.color": TEXT_2,
    "axes.grid": True,
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "legend.frameon": False,
    "savefig.dpi": 200,
})


def load_run(folder: Path):
    hist_path = folder / "locust_stats_history.csv"
    if not hist_path.exists():
        return None
    hist = pd.read_csv(hist_path)
    hist = hist[hist["Name"] == "Aggregated"].copy()
    for col in ["Requests/s", "Failures/s", "Total Request Count", "Total Failure Count",
                "Total Average Response Time", "User Count"]:
        hist[col] = pd.to_numeric(hist[col], errors="coerce")
    t0 = hist["Timestamp"].min()
    hist["t"] = hist["Timestamp"] - t0

    cluster = pd.DataFrame()
    cluster_path = folder / "cluster.csv"
    if cluster_path.exists():
        cluster = pd.read_csv(cluster_path)
        for col in cluster.columns:
            cluster[col] = pd.to_numeric(cluster[col], errors="coerce")
        offset = 0.0
        info_path = folder / "run_info.json"
        if info_path.exists():
            start_unix = json.loads(info_path.read_text())["start_unix"]
            offset = t0 - start_unix
        cluster["t"] = cluster["elapsed_s"] - offset

    stats = pd.read_csv(folder / "locust_stats.csv")
    stats = stats[stats["Name"] == "Aggregated"].iloc[0]
    return {"hist": hist, "win": windowed(hist), "cluster": cluster, "stats": stats}


def label_and_colour(name, index):
    if name in KNOWN_RUNS:
        return KNOWN_RUNS[name]
    return name, EXTRA_COLOURS[index % len(EXTRA_COLOURS)]


def shade_stages(ax, bounds):
    for i, (_name, start, end, _users) in enumerate(bounds):
        if i % 2 == 1:
            ax.axvspan(start, end, color="#f4f4f4", zorder=0, linewidth=0)


def figure_with_load(runs, bounds, title, ylabel, plot_fn, filename, log_y=False):
    fig, (ax_load, ax) = plt.subplots(
        2, 1, figsize=(8, 5.2), sharex=True, gridspec_kw={"height_ratios": [1, 3], "hspace": 0.08}
    )
    xs, ys = [], []
    for _name, start, end, users in bounds:
        xs += [start, end]
        ys += [users, users]
    ax_load.plot(xs, ys, color=LOAD_GREY, linewidth=2)
    ax_load.set_ylabel("Users")
    ax_load.set_ylim(0, max(ys) * 1.35)
    for name, start, end, _users in bounds:
        ax_load.text((start + end) / 2, max(ys) * 1.12, name, ha="center", va="bottom",
                     fontsize=8.5, color=TEXT_2)
    shade_stages(ax_load, bounds)

    for i, (name, run) in enumerate(runs.items()):
        label, colour = label_and_colour(name, i)
        plot_fn(ax, run, label, colour)
    shade_stages(ax, bounds)
    ax.set_xlabel("Time since start of test (s)")
    ax.set_ylabel(ylabel)
    ax.set_xlim(0, bounds[-1][2])
    if log_y:
        ax.set_ylim(10, 5000)
        ax.minorticks_off()
    else:
        ax.set_ylim(bottom=0)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=3, fontsize=8.5,
              handlelength=1.6, columnspacing=1.2)
    fig.suptitle(title, x=0.02, ha="left", fontsize=12, color=TEXT)
    fig.savefig(FIGURES / filename, bbox_inches="tight")
    plt.close(fig)


def cumulative_at(hist, t):
    rows = hist[hist["t"] <= t]
    if rows.empty:
        return 0.0, 0.0, 0.0
    last = rows.iloc[-1]
    n = float(last["Total Request Count"])
    return n, n * float(last["Total Average Response Time"]), float(last["Total Failure Count"])


def interval_stats(hist, start, end):
    n0, s0, f0 = cumulative_at(hist, start)
    n1, s1, f1 = cumulative_at(hist, end)
    dn = n1 - n0
    return {
        "rps": dn / (end - start) if end > start else np.nan,
        "mean_rt": (s1 - s0) / dn if dn > 0 else np.nan,
        "failures": f1 - f0,
    }


def windowed(hist, width=10.0):
    end = hist["t"].max()
    rows = []
    for a in np.arange(0, end, width):
        b = min(a + width, end)
        stats = interval_stats(hist, a, b)
        stats["t"] = (a + b) / 2
        rows.append(stats)
    return pd.DataFrame(rows)


def pod_minutes(cluster, end_t):
    if cluster.empty or cluster["ready_replicas"].isna().all():
        return np.nan
    c = cluster[(cluster["t"] >= 0) & (cluster["t"] <= end_t)].dropna(subset=["ready_replicas"])
    if len(c) < 2:
        return np.nan
    integrate = getattr(np, "trapezoid", None) or np.trapz
    return float(integrate(c["ready_replicas"], c["t"]) / 60)


def main():
    FIGURES.mkdir(parents=True, exist_ok=True)
    skip = ("figures", "test", "memory_check")
    folders = sorted(p for p in RESULTS.iterdir()
                     if p.is_dir() and not p.name.startswith(skip))
    runs = {}
    for folder in folders:
        run = load_run(folder)
        if run is not None:
            runs[folder.name] = run
    if not runs:
        print("No results found. Run tools/run_experiment.py first.")
        return

    bounds = stage_bounds()
    end_t = bounds[-1][2]

    def plot_rt(ax, r, label, c):
        ax.plot(r["win"]["t"], r["win"]["mean_rt"], color=c, linewidth=2, label=label)
        ax.set_yscale("log")
        ax.set_yticks([20, 50, 100, 200, 500, 1000, 2000, 5000])
        ax.get_yaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    figure_with_load(runs, bounds, "Average response time (10 s windows, log scale)",
                     "Response time (ms)", plot_rt, "fig1_response_time.png", log_y=True)

    figure_with_load(
        runs, bounds, "Throughput (10 s windows)", "Requests per second",
        lambda ax, r, label, c: ax.plot(r["win"]["t"], r["win"]["rps"], color=c, linewidth=2, label=label),
        "fig2_throughput.png",
    )

    def plot_replicas(ax, r, label, c):
        if not r["cluster"].empty:
            ax.step(r["cluster"]["t"], r["cluster"]["ready_replicas"], where="post", color=c, linewidth=2, label=label)
    figure_with_load(runs, bounds, "Number of ready pods", "Ready pods", plot_replicas, "fig3_replicas.png")

    def plot_cpu(ax, r, label, c):
        if not r["cluster"].empty:
            ax.plot(r["cluster"]["t"], r["cluster"]["pods_cpu_millicores"], color=c, linewidth=2, label=label)
    figure_with_load(runs, bounds, "Total CPU used by the app pods", "CPU (millicores)", plot_cpu, "fig4_cpu.png")

    rows = []
    for i, (name, run) in enumerate(runs.items()):
        s = run["stats"]
        c = run["cluster"]
        requests = int(s["Request Count"])
        failures = int(s["Failure Count"])
        rows.append({
            "experiment": label_and_colour(name, i)[0],
            "requests": requests,
            "failure_rate_%": round(100 * failures / requests, 2) if requests else 0,
            "avg_response_ms": round(float(s["Average Response Time"]), 1),
            "median_ms": s["50%"],
            "p95_ms": s["95%"],
            "avg_throughput_rps": round(float(s["Requests/s"]), 2),
            "max_pods": int(c["ready_replicas"].max()) if not c.empty and c["ready_replicas"].notna().any() else "",
            "pod_minutes": round(pod_minutes(c, end_t), 1),
        })
    summary = pd.DataFrame(rows)
    summary.to_csv(FIGURES / "summary.csv", index=False)

    phase_rows = []
    for i, (name, run) in enumerate(runs.items()):
        h, c = run["hist"], run["cluster"]
        for stage, start, end, users in bounds:
            st = interval_stats(h, start, end)
            cs = c[(c["t"] >= start) & (c["t"] < end)] if not c.empty else c
            phase_rows.append({
                "experiment": label_and_colour(name, i)[0],
                "stage": f"{stage} ({users} users)",
                "throughput_rps": round(st["rps"], 2),
                "mean_response_ms": round(st["mean_rt"], 0),
                "failures": int(st["failures"]),
                "avg_pods": round(cs["ready_replicas"].mean(), 2) if not cs.empty else "",
                "avg_cpu_millicores": round(cs["pods_cpu_millicores"].mean(), 0) if not cs.empty else "",
            })
    phases = pd.DataFrame(phase_rows)
    phases.to_csv(FIGURES / "phase_summary.csv", index=False)

    pd.set_option("display.width", 200)
    print("\nWhole run summary\n", summary.to_string(index=False))
    print("\nPer stage summary\n", phases.to_string(index=False))
    print(f"\nFigures and tables saved in {FIGURES}")


if __name__ == "__main__":
    main()
