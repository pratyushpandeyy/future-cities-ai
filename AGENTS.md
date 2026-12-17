<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

---

# Future Cities AI — Coding Agent Instructions

These instructions apply to all coding agents (Claude, Gemini, or others) working in this repository.

1. **Read context first:** Before proposing or editing anything, read `PROJECT_CONTEXT.md` and `IMPLEMENTATION_STATUS.md`, and inspect `git status` and the relevant source files directly. Code and tests are the source of truth.
2. **Preserve completed work:** Do not modify or overwrite completed Stage 1 (1A, 1B, 1C) or Stage 2 (2A, 2B, 2C) implementations, tests, or user work unless explicitly instructed.
3. **Never overwrite historical experiment results:** Preserve existing experiment outputs (`backend/data/cache/lst/bengaluru/ml/experiments/` and `stage2c_hpo/`). Always write new experiments to clearly versioned output directories or filenames.
4. **Keep large artefacts out of Git:** Never commit or stage downloaded rasters, COGs, Landsat JSONL caches, Parquet datasets, trained `.cbm`/`.pkl` model files, local caches (`cache/`, `backend/cache/`, `backend/data/cache/`, `backend/data/raw/`), virtual environments, or `.env` secrets.
5. **Maintain scientific honesty:**
   - Do not turn missing values into `0.0`; preserve `NaN` / `unavailable=True`.
   - Do not conflate daytime Land Surface Temperature (`LST`) with 2m air temperature, UTCI, or human thermal comfort.
   - Do not treat resampled 30m Landsat `ST_B10` pixels as independent native-resolution thermal observations (~100m native TIRS resolution).
   - Do not claim that observational correlations or feature importances establish causal intervention effects.
   - Clearly distinguish implemented, partially implemented, and planned functionality.
6. **Prevent ML data leakage:** Always enforce the approved feature allowlist (`urban_lst_features.py`), use spatially/temporally blocked validation (never random row splits), fit all preprocessing inside training folds, and keep holdout sets strictly excluded from tuning and early stopping.
7. **Stay scoped:** Do not modify unrelated backend services, public API contracts, vulnerability formulas, or frontend components during offline ML or data-engineering tasks.
8. **Test and verify:** Add focused offline unit tests using synthetic fixtures for any new functionality. Report exact files changed, commands/tests actually run, verified results, and known limitations.
