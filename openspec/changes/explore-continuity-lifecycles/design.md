## Decisions

Drive real writes and overlapping streams with event barriers. Enumerate meaningful orderings at those barriers and read back through fresh connections. Track acknowledgements independently from disk contents. Observe ASGI commitment before releasing a delayed refusal. Exercise a disposable packaged server across process boundaries.

## Limits

This finite domain covers selected synchronization points. It excludes arbitrary OS scheduling, hard power loss, remote providers and physical devices. Timeouts bound stalled cases and cannot count as detection.
