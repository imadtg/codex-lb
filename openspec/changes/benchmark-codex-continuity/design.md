## Context

Sticky routing, quota depletion and accepted failures must be evaluated across turns. A final HTTP status cannot show duplicate execution.

## Goals / Non-Goals

Observe dispatches and client replies independently. Keep synthetic outcomes distinct from live availability. Do not contact real models.

## Decisions

Reuse the conversation driver and the real route fixture. Freeze the workload separately from exploratory seeds. Use disposable accounts and storage per case. Count only faults that actually fired. Preserve plans and observables without request contents. Compare the same adapter on different Git revisions.

## Risks / Trade-offs

Clock jitter can move a header outside the startup window. Report separately from stream correctness. HTTP adapters may avoid anchors. Mark those injections unexercised.
