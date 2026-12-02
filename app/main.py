import hashlib
import os
import socket
import time

from fastapi import FastAPI, Query

app = FastAPI(title="Cloud scaling demo")

POD_NAME = os.getenv("POD_NAME", socket.gethostname())
DEFAULT_ITERATIONS = int(os.getenv("WORK_ITERATIONS", "25000"))


@app.get("/")
async def health():
    return {"status": "ok", "pod": POD_NAME}


@app.get("/work")
def work(iterations: int = Query(DEFAULT_ITERATIONS, ge=1, le=1_000_000)):
    start = time.perf_counter()
    digest = b"cloud-computing"
    for _ in range(iterations):
        digest = hashlib.sha256(digest).digest()
    elapsed_ms = (time.perf_counter() - start) * 1000
    return {
        "pod": POD_NAME,
        "iterations": iterations,
        "compute_ms": round(elapsed_ms, 2),
        "result": digest.hex()[:16],
    }
