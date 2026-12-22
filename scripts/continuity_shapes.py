"""Reduce a stream of continuity log lines to anonymous workload dimensions."""

import json
import sys
from collections import Counter
from collections.abc import Iterable

from scripts.continuity_timeline import parse_event


def profile(lines: Iterable[str]) -> dict[str, dict[str, int]]:
    events: Counter[str] = Counter()
    shapes: Counter[str] = Counter()
    pools: Counter[str] = Counter()
    for line in lines:
        event = parse_event(line)
        if not event:
            continue
        record = event["record"]
        events[record] += 1
        if record == "continuity_decision" and event.get("stage") == "payload_portability":
            try:
                prefix = int(event["stored_count"])
                suffix = int(event["input_count"]) - prefix
            except (KeyError, ValueError):
                continue
            # Keep only bounded dimensions. A log verdict isn't a correctness label.
            if 1 <= prefix <= 1024 and 2 <= suffix <= 256:
                shapes[f"{prefix}+{suffix}"] += 1
        if record == "continuity_selection":
            try:
                count = int(event["candidates"])
            except (KeyError, ValueError):
                continue
            if 1 <= count <= 64:
                pools[str(count)] += 1
    return {"events": dict(events), "histories": dict(shapes), "pools": dict(pools)}


if __name__ == "__main__":
    print(json.dumps(profile(sys.stdin), sort_keys=True))
