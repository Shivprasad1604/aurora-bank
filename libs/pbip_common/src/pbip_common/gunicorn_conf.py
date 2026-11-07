"""Gunicorn hooks shared by the HTTP services (`gunicorn -c python:pbip_common.gunicorn_conf`).

Turns on prometheus_client multiprocess mode so `/metrics` aggregates every worker. The
directory must be set before prometheus_client is first imported: the value storage class is
chosen at import time, and forked workers inherit the master's choice.
"""

from __future__ import annotations

import os
import tempfile
from typing import Any

# A fresh private directory per master start, so a restart never reports old counters.
if not os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
    os.environ["PROMETHEUS_MULTIPROC_DIR"] = tempfile.mkdtemp(prefix="pbip-prometheus-")

# Imported after the env var above on purpose (see the module docstring).
from prometheus_client import multiprocess


def child_exit(server: Any, worker: Any) -> None:
    """Drop a dead worker's live gauges so restarts don't leave stale series behind."""
    multiprocess.mark_process_dead(worker.pid)  # type: ignore[no-untyped-call]
