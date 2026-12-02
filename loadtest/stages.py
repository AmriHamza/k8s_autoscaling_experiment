import os

STAGES = [
    ("Warm up", 60, 5),
    ("Medium load", 180, 20),
    ("High load", 180, 40),
    ("Cool down", 240, 10),
]


def time_scale() -> float:
    return float(os.getenv("LOAD_TIME_SCALE", "1.0"))


def stage_bounds():
    scale = time_scale()
    bounds, t = [], 0.0
    for name, duration, users in STAGES:
        bounds.append((name, t, t + duration * scale, users))
        t += duration * scale
    return bounds
