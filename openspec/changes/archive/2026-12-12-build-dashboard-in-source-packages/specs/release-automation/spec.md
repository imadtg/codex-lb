## ADDED Requirements

### Requirement: Python distributions include the dashboard

Non-editable Python builds SHALL include the dashboard entry point, JavaScript and CSS and SHALL fail if any of these are missing.

#### Scenario: Build directly from Git

- **WHEN** a Python frontend builds a wheel or source distribution from a clean checkout
- **THEN** the backend installs frontend dependencies from the frozen lockfile and compiles the dashboard before packaging

#### Scenario: Install from a source distribution

- **WHEN** a wheel is built from the published source distribution without Bun
- **THEN** the wheel contains the same dashboard assets as the source distribution

#### Scenario: Incomplete dashboard

- **WHEN** a non-editable build lacks the HTML entry point, JavaScript or CSS after asset preparation
- **THEN** the build fails

#### Scenario: Editable install

- **WHEN** a developer installs the Python project in editable mode
- **THEN** installation skips dashboard compilation and asset checks
