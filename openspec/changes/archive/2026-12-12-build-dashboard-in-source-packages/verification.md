# Verification

Compared a clean archive of upstream `ce2667856` with the same Python and frontend sources plus this build hook and Hatch configuration.

- The baseline direct wheel failed the package verifier with all three asset classes absent.
- `uv build --wheel` compiled the dashboard. A second build through `uv build --sdist` and `uv build --wheel <sdist>` with Bun absent during the last step produced the same 89 dashboard files byte for byte. All 17 local entry point references resolved.
- A temporary editable install succeeded without Bun or any dashboard assets. A prepared source tree without frontend sources rejected missing HTML, JavaScript and CSS individually, then built with a complete set. The Nix source lists include the hook. Nix itself was unavailable locally.
- The package verifier rejected a deliberately mismatched sdist and wheel. Ruff checks and formatting passed.
- Strict change and release-automation validation passed. Standard validation passed all 67 canonical specs. The repository-wide strict run flagged pre-existing length warnings in 59 other capabilities.

After refreshing the base to `26dfc8607`, a clean source-distribution build and its derived wheel passed the asset verifier again. The final patched application also passed a direct source wheel build and verification.
