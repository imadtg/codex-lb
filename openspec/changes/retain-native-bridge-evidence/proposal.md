## Why
Upstream now preserves inline developer messages and advances ownership while transcript batches can be in flight. The fork must keep verified history usable without treating missing output as complete.

## What Changes
- Validate plain inline instructions at the existing completed-turn boundary.
- Keep cancellation evidence across same-instance ownership changes.

## Impact
- Native Responses replay and both bridge transcript formats. No new settings or schema.
