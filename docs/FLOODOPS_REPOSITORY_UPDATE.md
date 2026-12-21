# FloodOps 2.0 repository update

This update pack publishes the integrated dashboard snapshot and the accompanying source tree while preserving the existing repository and Git history.

## What is included

- Updated Python engine and Stage 4 source modules.
- Standalone synthetic Drainage Simulation model and configuration.
- Dashboard templates, ML mode assets, event-ledger logic, map assets and build/serve scripts.
- Updated tests and `docs/KNOWN_ISSUES.md` / `docs/PIPELINE.md`.
- Integrated single-file dashboard published as `FloodOps_Dashboard_final.html` at the repository root for GitHub Pages.
- A revised root README that distinguishes the static dashboard from locally served Python-backed workflows.

## Preserved intentionally

- The existing root `LICENSE` file. Do not replace it during the merge.
- The existing root `index.html`, which remains the earlier drainage-module demonstration.
- Existing repository history, branches and `.git` metadata.
- Existing root documentation such as `docs/architecture.png`.

## Important limitations

- The integrated HTML uses embedded synthetic scenario outputs when hosted statically. GitHub Pages does not run the Python API service.
- The project remains a research prototype with synthetic/provisional model inputs; see `floodops/docs/KNOWN_ISSUES.md` and `floodops/data/DATA_LICENSE.md`.
- The final dashboard build pipeline has missing intermediate artifacts noted in `floodops/docs/PIPELINE.md`.
- Do not remove or rewrite earlier commits to make this update appear earlier. The new commit should retain its actual date.

## Suggested commit message

`Publish integrated FloodOps 2.0 dashboard and updated source`
