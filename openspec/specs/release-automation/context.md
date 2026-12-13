# Dashboard packaging

When uvx installs from Git, it builds a wheel directly from the selected revision. To test this path, run `uv build --wheel` in a clean checkout with Bun on the build path and access to the locked frontend dependencies. Hatch runs the same build for an sdist. The sdist carries compiled assets so subsequent wheel builds can run without Bun.

Nix supplies those assets from its own frontend derivation. A missing HTML entry point, JavaScript bundle or stylesheet stops the package build. Editable installs skip this work, so run `make frontend-build` separately when serving the dashboard from a development checkout.
