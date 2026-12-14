## Context

Two independent producer lanes write to the same SQLite store as bridge operations.

## Goals / Non-Goals

Coordinate local writers without serializing analytical reads. Leave external writers and the PostgreSQL transaction model alone.

## Decisions

Enter the local writer section before opening the generation session. Hold it through commit or rollback. Check the database clock and leadership inside each transaction. Keep the cancellation deadline around queueing and cleanup together.

## Risks / Trade-offs

A waiting producer can lose its lease. The existing database fence still decides eligibility. Cross-process contention and slow reads can still time out.
