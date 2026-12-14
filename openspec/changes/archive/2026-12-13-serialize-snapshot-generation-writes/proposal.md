## Why

Snapshot claims have failed while waiting on the SQLite writer. Bridge state writes use a local queue that snapshot workers bypass.

## What Changes

Use the shared SQLite writer section for short generation transactions only.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `query-caching` coordinates background publication with local SQLite writers.

## Impact

Snapshot scheduler and tests. No migration or timeout changes.
