# Design

## Context

Git installs bypass the frontend steps in the release workflow. Hatch already packages generated files under `app/static`.

## Goals / Non-Goals

Bundle the dashboard in Python distributions without changing the frontend toolchain, editable development or container builds.

## Decisions

Use one Hatch hook for both distribution targets. When the frontend source is present, build it with the locked dependencies even if an old dashboard exists. Omit the frontend workspace from the sdist so its wheel build uses the bundled assets. Nix already supplies a prebuilt dashboard in its filtered Python source. Include the hook in both Nix source sets.

## Risks / Trade-offs

Git installs need Bun and access to the locked dependencies. A missing tool, failed build or incomplete asset set must stop packaging. Editable installs still require a separate dashboard build for local UI testing.
