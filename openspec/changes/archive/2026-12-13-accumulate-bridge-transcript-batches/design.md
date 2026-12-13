# Design

## Context

Upstream drains every remaining batch in a burst, including its partial tail. The old fork let all partial batches wait for the configured interval.

## Goals / Non-Goals

Group paced arrivals and retain prompt backlog drain. Leave the upstream SQLite connection handling, terminal task ownership and database schema intact.

## Decisions

Use a monotonic timestamp for each queue's first arrival. Recompute deadlines on wake. Mark queued work eligible when the batch fills or its oldest deadline passes. A writer handles at most one batch per eligible operation per pass and checks that the selected queue still belongs to that operation after acquiring the writer lock. Explicit drains bypass scheduling.

## Risks / Trade-offs

An interrupted write has an ambiguous outcome. Invalidate only the affected transcript so a terminal marker cannot make incomplete history replayable. A quiet operation may hold its initial partial batch for one flush interval.
