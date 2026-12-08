"""Read-only cumulative bridge counters; sampled only by the monitor client."""

import resource
import sys
import time


def sample() -> dict[str, float]:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"cpuSeconds": time.process_time(), "uptimeSeconds": time.monotonic(),
            "peakResidentBytes": float(peak if sys.platform == "darwin" else peak * 1024)}
