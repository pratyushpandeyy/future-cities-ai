# Future Cities AI --- Gemini Project Handoff

**Prepared:** 11 November 2026\
**Repository:** `future-cities-ai`\
**Local path previously used:** `C:\Users\theol\future-cities-ai`\
**Near-term focus:** Bengaluru high-resolution climate-vulnerability
pilot.

> This is transferred context, not a substitute for inspecting the
> current repository. The actual code, tests, environment files, and Git
> diff are the source of truth. Some older project documentation
> predates the Bengaluru H3 work.

## 1. Product and current direction

Future Cities AI is an AI-powered future-habitability and climate
decision-intelligence product. It combines climate projections,
environmental and socioeconomic data, interpretable risk metrics,
evidence retrieval, and LLM explanations.

The direction has narrowed pragmatically: **ship one deeply informative
city first --- Bengaluru --- rather than claiming uniformly
high-resolution coverage of the whole world.** The pilot should analyse
neighbourhood-scale differences using a common H3 grid and defensible
data.

Example questions: - How exposed is Whitefield to future heat? - Which
Bengaluru neighbourhoods have lower heat exposure and better green
cover? - How do population, roads, green cover, and future climate
combine to affect vulnerability?

The goal is a credible, demonstrable product for job applications, with
expansion to other cities later.

## 2. Non-negotiable scientific principles

1.  Never invent data. Missing data must be unavailable/unknown, not
    fabricated or silently converted to zero.
2.  H3 is an analytical/join grid. It does **not** increase the native
    resolution of WorldClim or any other source raster.
3.  Preserve provenance: value, unit, provider, dataset, reference
    year/climatological period, native resolution where known,
    sampling/aggregation method, confidence, and fallback state.
4.  Separate raw source values from derived metrics. Expose formulas and
    inputs for derived indices.
5.  Prefer interpretable component indices over an arbitrary monolithic
    "livability score".
6.  Existing ML adjustment labels were generated from proxy/rule-based
    formulas, not observed health/migration/infrastructure outcomes. Do
    not present the model as scientifically validated against real-world
    outcomes.
7.  The LLM interprets evidence; it must not invent climate numbers or
    unsupported claims.
8.  Stop adding disconnected providers until the existing Bengaluru
    layers are joined into a useful product.

## 3. Stack and repository map

-   Frontend: Next.js 16.2.6, TypeScript/React, Mapbox; under
    `frontend/`.
-   Backend: Python, FastAPI, Pydantic, SQLAlchemy, PostGIS; under
    `backend/`.
-   Local URLs previously used: frontend `http://localhost:3000`,
    backend `http://127.0.0.1:8000`, Swagger
    `http://127.0.0.1:8000/docs`.

Important frontend files previously identified: -
`frontend/app/map/page.tsx` - `frontend/components/MapboxView.tsx` -
`frontend/components/IntelligencePanel.tsx` -
`frontend/components/SearchScenarioBar.tsx` -
`frontend/lib/api/mockClient.ts` (despite its name, it now calls the
real FastAPI backend; rename only as a separate cleanup) -
`frontend/lib/climateOverlaySimulation.ts`

FastAPI/Spring Boot analogies useful when explaining the code: - FastAPI
route/router ≈ `@RestController` - `app.include_router(...)` ≈
registering controller routes - service module ≈ `@Service` - Pydantic
schema ≈ request/response DTO - SQLAlchemy model ≈ JPA `@Entity` -
Uvicorn ≈ application server/runtime

Previously identified global route modules include health, search,
spatial, region, scenario, climate, data_pipeline, environment, explain,
rag, recommendations, advisor, saved_scenarios, and admin. Recent
`urban_*` routes have been added; inspect `backend/app/main.py` for the
exact current list.

## 4. Bengaluru H3 pilot --- reported implementation state

### 4.1 H3 grid --- implemented

Files: - `backend/app/services/urban_grid.py` -
`backend/app/api/routes/urban_grid.py` - schemas in
`backend/app/models/schemas.py` - tests:
`backend/tests/test_urban_grid.py`

Endpoint:

``` http
GET /api/urban-grid?location=Whitefield&resolution=8
```

Uses a local Bengaluru boundary seed (`bangalore_urban.geojson`) and the
H3 library to generate real H3 cell IDs/polygons. Unsupported cities
return `supported=false`. A prior probe returned 143 cells at resolution
6. The pilot boundary path was selected for speed and `boundary_id` was
reported as null. The service filters using cell centroids; do not claim
exact fractional clipping of boundary cells.

### 4.2 OSM urban network --- implemented; persistent cache outstanding

Files: - `backend/app/services/urban_network.py` -
`backend/app/api/routes/urban_network.py` - tests:
`backend/tests/test_urban_network.py`

Endpoint:

``` http
GET /api/urban-network?location=Whitefield&h3_resolution=8&limit=50
```

Dependencies added: `osmnx`, `networkx`.

Reported per-cell metrics: - road length/density - node/edge counts -
intersection count/density - average node degree - dead ends - network
connectivity score - nearest hospital/park distance

The Bengaluru walking graph is cached in process memory using
`lru_cache`; OSMnx HTTP caching is enabled; spatial bins reduce repeated
per-cell graph scans. Unsupported cities and Overpass failures are
handled gracefully.

Limitations: - nearest hospital/park distances were reported as
geodesic, not walking-network route distances - live Overpass
first-build duration was not benchmarked - in-memory graph cache is lost
after backend restart

**Outstanding task: persist the processed graph.** Desired load order:

``` text
in-memory graph
→ valid versioned persisted GraphML graph
→ OSMnx / Overpass build
→ graceful network_unavailable
```

Use a gitignored path such as `backend/data/cache/urban_network/`,
version the cache, write to a temporary file then atomically replace,
handle corrupt/incompatible files, add offline mocked
serialization/loading tests, and preserve the public API.

The user started this task in Codex, but it hit a usage limit after
reading `README.md`, `urban_network.py`, `.gitignore`, and
`test_urban_network.py`. A screenshot showed only about 1m33s of work
and no confirmed implementation. **Inspect `git status` and `git diff`;
do not assume persistence was completed.**

### 4.3 Urban environment / land cover --- implemented

Files: - `backend/app/services/urban_environment.py` -
`backend/app/api/routes/urban_environment.py` -
`backend/tests/test_urban_environment.py`

Endpoint:

``` http
GET /api/urban-environment?location=Whitefield&h3_resolution=8&limit=50
```

Reported behaviour: - reuses Bengaluru H3 cells - samples local ESA
WorldCover within cells using deterministic multi-point sampling -
derives green-cover, built-up, water, bare-land fractions, dominant
land-cover class, entropy - derives imperviousness, green-buffer, and
urban-heat-retention proxies - batches raster access rather than
reopening the same raster for every cell - elevation is
unavailable/disabled unless `REMOTE_ENVIRONMENTAL_FEATURES_ENABLED=true`

Caveat: land-cover-derived heat-retention/green-buffer values are
proxies, not direct temperature measurements.

### 4.4 Future climate exposure --- implemented

Files: - `backend/app/services/urban_climate.py` -
`backend/app/api/routes/urban_climate.py` -
`backend/app/services/climate_data/processors/geotiff_sampler.py` -
schemas and `backend/tests/test_urban_climate.py`

Endpoint:

``` http
GET /api/urban-climate?location=Whitefield&year=2050&scenario=ssp245&h3_resolution=8&limit=50
```

Reported behaviour: - reuses Bengaluru H3 cells - samples local
WorldClim CMIP6 GeoTIFFs for `future_tmax_c`, `future_tmin_c`,
`future_precipitation_mm` - derives daytime heat exposure, nighttime
heat exposure, thermal range, precipitation exposure - does not
calculate precipitation-change percentage without a real historical
baseline - requested year 2050 maps to WorldClim climatology
`2041–2060` - native climate resolution reported as 2.5 arc-minutes -
bulk-samples cells after opening each relevant raster once - does not
fabricate humidity, wind, or solar variables

**Critical caveat:** H3 resolution is not climate-native resolution.
Multiple H3 cells can legitimately receive identical WorldClim values.
Do not invent microclimate differences through interpolation.

Codex-reported local smoke timings: 3 cells \~1040 ms (cold read), 50
cells \~133 ms, 200 cells \~357 ms. These are not production benchmarks.

### 4.5 WorldPop population --- provider integration implemented; real raster not activated

Files: - `backend/app/services/population_data.py` - updated
`UrbanPopulationProvider` in `urban_environment.py` -
`backend/scripts/prepare_worldpop_bengaluru.py` -
`backend/tests/test_population_data.py` - `.env.example` contains
`WORLDPOP_BENGALURU_RASTER_PATH=`

Selected source: - WorldPop / University of Southampton - India 2020
dataset - approximately 100m native resolution - source pixels represent
population counts, not density - India raster reported as about 1.5 GB

Aggregation design: - sum population-count pixels inside each H3 cell
polygon - divide by H3 cell area in km² to calculate people/km² - expose
publisher, reference year, native resolution, and aggregation method -
do not turn baseline 2020 population into a 2050 projection

Preparation script can download the India raster and clip it to
Bengaluru. Expected cache path:

``` text
backend/data/cache/population/worldpop/bengaluru/worldpop_ind_ppp_2020_bengaluru.tif
```

**Important:** no real WorldPop raster was downloaded during
implementation. Until the script is run and the raster is
configured/found, population remains unavailable. The code path and
offline fixture tests exist, but population is not data-active.

Codex reported the broader urban pilot suite passed 37 tests. These are
agent-reported results, not independently rerun for this handoff.

### 4.6 Pilot status summary

  -----------------------------------------------------------------------
  Layer                   Status                  Caveat
  ----------------------- ----------------------- -----------------------
  Bengaluru H3 grid       Implemented             local seed boundary;
                                                  centroid filter

  OSM network             Implemented +           geodesic POI distances;
                          GraphML persisted       versioned GraphML + POI
                                                  cache (`v1`)

  ESA WorldCover          Implemented             heat/green metrics
  environment                                     include proxies

  WorldClim CMIP6 future  Implemented             coarse native
  climate                                         resolution; H3 is a
                                                  join grid

  WorldPop population     Implemented +           2020 baseline (~100m);
                          Activated (1.5 MB)      clipped Bengaluru cache
                                                  active on disk

  Unified per-cell        Implemented             `GET /api/urban-intelligence`
  feature package                                 joins strictly by `h3_cell_id`

  Vulnerability engine    Implemented             `GET /api/urban-vulnerability`
                                                  with IPCC components &
                                                  3-regime sensitivity

  Bengaluru map           Implemented             `BengaluruH3Inspector.tsx`
  visualization                                   + `MapboxView.tsx` H3
                                                  hex choropleth & drawer

  Advisor integration     Implemented             `advisor_engine.py` attaches
                                                  `urban_h3_evidence` + focal
                                                  H3 cell & rankings       
  -----------------------------------------------------------------------

## 5. Earlier global climate platform context

The repository also contains the older global climate-intelligence
architecture; do not casually remove it while focusing on Bengaluru.

Previously identified modules: - `backend/app/services/simulation.py`
--- scenario orchestration - `backend/app/services/climate_engine.py`
--- deterministic scoring - `feature_engineering.py`,
`feature_harvesting.py`, `feature_cache.py` -
`climate_data/climate_data_broker.py` -
`climate_data/climate_raster_service.py` -
`climate_data/climate_surface_service.py` - climate providers including
local WorldClim and NASA NEX - `environmental_data.py` -
`rag_retrieval.py` - `ai_explanation.py` - `advisor_parser.py`,
`advisor_engine.py` - recommendation and saved-scenario services

Earlier global API families included `/api/search`,
`/api/spatial/resolve`, `/api/region-boundary`, `/api/scenario/score`,
`/api/scenario/compare`, `/api/climate/*`, `/api/features/*`,
`/api/environment/context`, `/api/explain`, `/api/advisor/query`,
`/api/recommendations`, and `/api/scenarios/*`. Verify current exact
routes in code.

Older data/model context: - local WorldClim CMIP6 subset was reported as
\~15.5 GB - models included MPI-ESM1-2-HR, MIROC6, CNRM-CM6-1 -
scenarios SSP245 and SSP585 - periods 2021--2040, 2041--2060,
2061--2080, 2081--2100 - older feature cache stored compact feature
vectors rather than full global rasters - older ridge/linear ML model
predicts score adjustments using proxy/rule-generated labels; not
validated against observed outcomes - older RAG retrieval was
keyword/token based, not mature vector retrieval

Earlier conceptual architecture:

``` text
natural-language query + user constraints
→ geocoding
→ boundary/spatial resolution
→ climate/environment/socioeconomic providers
→ unified feature package
→ interpretable component indices
→ optional ML adjustment
→ curated RAG evidence
→ LLM explanation
→ map/timeline/comparison
```

For the current pilot, apply this to the H3 layers without forcing a
global refactor first.

## 6. Recommended next implementation sequence

### Step 0 --- establish actual state

1.  Run `git status --short`.
2.  Inspect `git diff` and untracked files.
3.  Inspect the actual four H3 services, routes, and tests.
4.  Check whether GraphML persistence exists.
5.  Check whether a WorldPop raster exists and is configured.
6.  Do not overwrite uncommitted user work.
7.  Run focused tests.

### Step 1 --- finish OSM persistence

Complete versioned GraphML persistence only if missing. Preserve
endpoint/API; handle corrupt cache and Overpass failure; add offline
tests; ensure generated cache is gitignored.

### Step 2 --- activate WorldPop

Inspect the preparation script, check disk space (user previously
estimated \~20 GB local storage), download/clip only what is required
for Bengaluru, configure the raster path, and verify plausible real
population counts/densities for several cells. Keep the raster out of
Git.

### Step 3 --- build unified H3 feature package

Create a canonical per-cell package joining: - H3 geometry/metadata -
network metrics - land-cover/environment metrics - population metrics -
future climate metrics

Join only by exact `h3_cell_id`, never array position. Preserve
provenance, units, source, reference year/period, native resolution,
aggregation method, confidence, and missing/fallback state. Missing
values must not become zero. Include completeness/data-quality summaries
and tests for mismatched IDs, missing layers, partial data, unsupported
city, and deterministic output.

Possible endpoint:

``` http
GET /api/urban-intelligence?location=Bengaluru&year=2050&scenario=ssp245&h3_resolution=8&limit=...
```

Inspect existing route conventions before choosing the name.

### Step 4 --- interpretable vulnerability indices

Potential components: - heat exposure / thermal stress - flood exposure
only if defensible flood hazard data exists (rainfall alone is not a
flood map) - population exposure/density - green-space deficit /
heat-buffer proxy - network/accessibility - water stress only with a
real source - air-quality exposure only with a reliable source

For each component define inputs, formula, normalization,
directionality, missing-data handling, confidence, and coverage.
Distinguish hazard, exposure, sensitivity, and adaptive capacity.
Explain and test weights; include sensitivity analysis. Do not claim
causal certainty or household-level health risk without evidence.

Conceptual framing:

``` text
risk/vulnerability ≈ hazard × exposure × sensitivity,
moderated by adaptive capacity
```

Do not apply mechanically without defensible variables and
normalization.

### Step 5 --- Mapbox visualization

Connect unified H3 features to the existing map: - H3 polygons colored
by selected feature/index - legends and units - layer selector for
climate, population, green cover, network, vulnerability - click cell to
inspect metrics and provenance - missing-data/confidence states -
distinguish H3 display resolution from source-native resolution -
compare years/scenarios where supported - never style simulated fallback
as real data

### Step 6 --- advisor integration

After the package and indices are stable, connect the advisor to the
same evidence. It should explain why a cell/area is more or less
vulnerable, identify sources, communicate uncertainty, and never invent
underlying numerical evidence.

### Step 7 --- deployment and finish

-   avoid raw global raster downloads in deployment image
-   use hosted PostGIS for boundaries and compact feature cache if
    useful
-   use object storage only for selected raster assets if needed
-   use environment variables for credentials/configuration
-   document setup and data preparation
-   create a reproducible Bengaluru demo path
-   defer auth/payments/complex DevOps unless required for the demo

## 7. Storage philosophy

The user previously estimated \~20 GB local storage and wants low-cost
deployment. Prefer remote/cloud access where practical, city-specific
subsets, compact derived feature caches, and ignored local cache
directories. Never commit large OSM GraphML, WorldPop GeoTIFFs, or raw
climate rasters.

## 8. How to collaborate with the user

-   Act as a technical product/architecture partner and coding-agent
    prompt writer.
-   The user often wants prompts for the coding agent rather than code
    written directly in chat.
-   Inspect actual code before proposing edits.
-   Use small, focused tasks with exact files and acceptance criteria;
    avoid repeatedly scanning unrelated repository areas.
-   Before edits, briefly state the plan.
-   Do not modify frontend for backend-only tasks.
-   Preserve public API compatibility unless explicitly asked.
-   Reuse existing providers/services instead of creating parallel
    stacks.
-   Add offline tests with mocks/fixtures; do not make unit tests depend
    on Overpass or internet.
-   Run focused tests and adjacent pilot tests.
-   Report exact files changed, tests run, actual results, actual
    datasets used, and limitations.
-   Never claim a dataset was downloaded or activated unless it was.
-   Never claim tests passed unless they ran in the current checkout.
-   Avoid broad refactors, premature abstractions, arbitrary weights,
    and ungrounded performance claims.
-   The user has some Spring Boot experience and is learning
    FastAPI/Python; explain with Spring analogies when useful.
-   For learning, explain code step-by-step, beginner-friendly but
    technically accurate.
-   The user is time-constrained and wants to ship a credible end-to-end
    Bengaluru experience.

## 9. First prompt for Gemini: read-only repository audit

``` text
You are taking over an existing project called Future Cities AI.

Read GEMINI.md and this handoff document. Then inspect the actual repository, especially:
- README.md
- backend/app/main.py
- backend/app/models/schemas.py
- backend/app/services/urban_grid.py
- backend/app/services/urban_network.py
- backend/app/services/urban_environment.py
- backend/app/services/urban_climate.py
- backend/app/services/population_data.py
- the corresponding urban_* routes and tests
- frontend map components and API client

This is an existing project, not a greenfield build.

For this first task, DO NOT edit files, install dependencies, download data, or run destructive commands.

First:
1. Report actual repository structure.
2. Compare implementation against the handoff.
3. Identify what is implemented versus merely planned.
4. Inspect git status and uncommitted changes; do not overwrite them.
5. Identify whether OSM GraphML persistence exists.
6. Identify whether a real WorldPop raster is present and configured.
7. Run only safe, focused tests if practical.

Then provide:
- accurate current-state architecture
- discrepancies in this handoff
- three highest-priority next tasks
- correctness/scientific issues

Do not implement anything until I approve the plan.
```

## 10. Official Gemini context references

-   Gemini CLI `GEMINI.md` context files:
    https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/gemini-md.md
-   Gemini CLI memory/context management:
    https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/tutorials/memory-management.md
-   Gemini Code Assist agent-mode context:
    https://docs.cloud.google.com/gemini/docs/codeassist/use-agentic-chat-pair-programmer

**Transfer rule:** Treat this handoff as prior context. Treat the
checked-out repository and current Git diff as truth. Update this
handoff when implementation status materially changes.
