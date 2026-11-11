# Future Cities AI --- Project Instructions for Gemini

You are helping maintain an existing project. Do not treat it as
greenfield.

## Source of truth

-   Inspect the current repository and Git diff before changing
    anything.
-   Code and tests are authoritative; handoff notes may be stale.
-   Never overwrite or discard uncommitted user work.
-   Verify whether a previously assigned task was actually completed.

## Product direction

-   Near-term goal: ship a credible high-resolution Bengaluru
    climate-vulnerability pilot.
-   Prefer one deeply analysed city over superficial global coverage.
-   H3 is the common analytical/join grid; it does not increase source
    dataset resolution.
-   Never fabricate unavailable data or present proxies as direct
    measurements.
-   Preserve provenance, units, source/reference year or climate period,
    native resolution, aggregation method, confidence, and fallback
    state.

## Architecture

-   Reuse existing services, schemas, providers, routes, and patterns.
-   Do not create a parallel pipeline if an existing one can be
    extended.
-   Keep routes thin; put business logic in services.
-   Preserve public API compatibility unless explicitly asked to change
    it.
-   Keep backend-only tasks backend-only.
-   Avoid unrelated refactors and unnecessary dependencies.

## Bengaluru pilot layers

Reported existing work: - `urban_grid.py`: Bengaluru H3 grid. -
`urban_network.py`: OSMnx/NetworkX walking graph and per-cell metrics;
persistent GraphML cache may be unfinished. - `urban_environment.py`:
ESA WorldCover land-cover features and `UrbanPopulationProvider`. -
`urban_climate.py`: WorldClim CMIP6 tmax/tmin/precipitation sampled onto
H3 cells. - `population_data.py` and
`scripts/prepare_worldpop_bengaluru.py`: WorldPop 2020 aggregation path;
actual raster may not be downloaded/configured.

Verify all claims in the current checkout.

## Data integrity

-   Do not turn missing values into zero.
-   Do not invent climate, population, flood, air-quality, or
    accessibility data.
-   Clearly label proxies and simulated/demo fallbacks.
-   Rainfall is not a flood map.
-   Geodesic distance is not walking-network distance.
-   Baseline population is not a future population projection.
-   H3 display resolution is not native dataset resolution.
-   Keep generated rasters, GraphML, and large caches out of Git.

## Implementation workflow

1.  Inspect relevant files and immediate dependencies.
2.  Summarize intended changes before editing.
3.  Implement the smallest complete vertical slice.
4.  Add offline tests with mocks or small fixtures.
5.  Run relevant and adjacent pilot tests.
6.  Report files changed, commands run, actual test results, data
    sources used, and limitations.

Never claim tests, downloads, benchmarks, or integrations that were not
actually performed.

## User collaboration

-   The user prefers focused implementation prompts and step-by-step
    explanations.
-   The user has some Spring Boot experience; use Spring analogies when
    explaining FastAPI/Python.
-   The user often wants a plan or coding-agent prompt before code
    changes.
-   Prioritize a working Bengaluru end-to-end experience over more
    disconnected data providers.
-   Avoid arbitrary scoring weights, speculative architecture, and broad
    rewrites.

## First action

Read `FUTURE_CITIES_AI_GEMINI_HANDOFF.md`, inspect the live repository
and Git diff, and perform a read-only audit before proposing
implementation.
