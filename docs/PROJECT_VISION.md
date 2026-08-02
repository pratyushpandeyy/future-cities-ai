# Future Cities AI

An AI-powered geospatial urban intelligence platform that visualizes future livability, climate risk, and cultural impacts across global cities through interactive maps and narrative storytelling.


# Future Cities AI — Project State Summary

## Project Vision

Future Cities AI is an AI-powered geospatial urban intelligence platform focused on future livability, climate risk, and urban experience simulation.

The product combines:

* geospatial intelligence
* climate risk visualization
* AI-generated narratives
* interactive maps
* future scenario simulation
* personalized urban risk analysis

The long-term vision is to create a cinematic, immersive GeoAI product where users can explore how climate change reshapes cities, neighborhoods, mobility, culture, and quality of life.

The app should feel closer to:

* Apple Maps
* sci-fi urban interfaces
* climate intelligence platforms
* sports/culture overlays
* cinematic simulation systems

NOT:

* a corporate dashboard
* generic admin SaaS UI

The project aesthetic is extremely important.

---

# Core Product Direction

The application is evolving from:
“city cards + static risk UI”

toward:
“interactive climate simulation engine.”

The intended flow is:

1. User searches any city/province/neighborhood
2. System maps it to:

   * region
   * province/state
   * climate zone
   * nearest climate grid cell
3. System extrapolates:

   * future heat risk
   * flood risk
   * AQI comfort
   * outdoor livability
   * green cover effects
4. User explores:

   * future years
   * warming scenarios
   * overlays
   * local neighborhood conditions
5. AI explains:

   * why risks exist
   * how urban structure affects exposure
   * future urban outcomes
   * personalized impact

---

# Key Product Concepts

## 1. GeoAI Urban Simulation

Core product identity:

* future livability simulator
* geospatial climate intelligence
* city-scale + neighborhood-scale reasoning

## 2. Climate Scenario Simulation

The system should support:

* year-based simulation
* warming-level simulation

Examples:

* 2025
* 2030
* 2040
* 2050

AND:

* +1.5°C
* +2.0°C
* +3.0°C
* +4.0°C

The user should eventually be able to:

* manually choose warming level
* use AI-predicted warming levels

## 3. Personalized Risk Analysis

Future user inputs:

* age
* commute style
* work type
* health sensitivity
* family structure

The system should explain:
“Would this area remain livable for this user profile?”

## 4. Football / Culture Layer

Football remains an optional differentiator layer.

Examples:

* outdoor football comfort
* stadium heat exposure
* matchday climate impact
* sports district resilience
* nightlife/outdoor recreation comfort

This is NOT the main product but acts as:

* cultural lens
* uniqueness factor
* storytelling enhancer

---

# Current Technical Stack

## Frontend

* Next.js App Router
* TypeScript
* TailwindCSS
* Framer Motion

## Mapping

* Mapbox GL JS

## Development

* VS Code
* Codex extension
* GitHub repo connected
* npm + Node.js setup complete

---

# Current Folder Structure

Important folders:

* /app
* /components
* /docs
* /lib
* /data

Important docs:

* PROJECT_VISION.md
* ARCHITECTURE.md
* TASKS.md

Suggested future doc:

* PROJECT_STATE.md

---

# Current UI/Frontend State

## Landing Page

Already implemented:

* cinematic dark UI
* animated glowing backgrounds
* Framer Motion effects
* premium typography
* “Enter the Map” CTA
* city intelligence preview cards

## City Cards

Cities:

* Mumbai
* Bangalore
* Madrid
* Istanbul
* Manchester

Each card contains:

* livability score
* heat risk
* flood risk
* green cover
* cultural note

Cards have:

* hover animations
* glow effects
* premium translucent styling

---

# Current /map Page State

Already implemented:

* fullscreen dark geospatial interface
* left overlay control panel
* right intelligence panel
* timeline slider
* Mapbox integration
* glowing city markers
* local area risk inspector
* selected urban cell marker
* simulated risk calculations

## Current overlays

* Heat Risk
* Flood Risk
* Air Quality
* Green Cover
* Water Stress
* Culture/Sports Lens

## Intelligence panel currently contains

* livability score
* heat risk
* flood risk
* green cover
* future summary
* sports/culture impact
* local area risk section

---

# Current Mapbox Setup

Mapbox GL JS is integrated.

Using:

* web map loads only

NOT using:

* navigation
* trips
* routing
* geofencing

Current usage risk is extremely low.

Important env variable:
.env.local

Contains:
NEXT_PUBLIC_MAPBOX_TOKEN=...

This file should NEVER be committed.

---

# Important Engineering Concepts Discussed

## 1. Context Windows

Codex/chat sessions eventually compact/summarize context.

Solution:

* maintain architecture docs
* store project state
* use reusable onboarding summaries

## 2. Secret Management

Use:
.env.local

Never commit:

* API keys
* tokens
* backend secrets

## 3. AI-Assisted Engineering Workflow

Workflow currently:

* VS Code
* Codex
* localhost
* iterative prompting
* manual review of changes
* Git commits

---

# Intended Future Architecture

## Search System

Eventually:

* user enters any city/neighborhood
* system geocodes location
* maps to province/climate cell
* extrapolates regional climate predictions

Not limited to hardcoded cities.

## Province/Grid-Cell Reasoning

Core future logic:
location → province → climate zone → local adjustment

This is a major architectural direction.

## ML / AI Usage

### AI layer

Used for:

* explanation
* reasoning
* narrative generation
* personalization
* urban simulation storytelling

### ML layer

Used for:

* risk scoring
* clustering
* extrapolation
* spatial inference
* climate adjustment
* livability modeling

---

# Planned Next Features

## Immediate next tasks

1. Search bar
2. Global warming slider
3. Predicted warming badge
4. Predicted Mode vs Manual Mode
5. Dynamic risk recalculation
6. AI projection explanations

## Medium-term tasks

1. Real geocoding
2. Province-level extrapolation
3. Climate grid mapping
4. Real raster overlays
5. GeoJSON boundaries
6. Heatmap layers
7. Satellite-derived vegetation metrics

## Long-term tasks

1. Multi-agent climate reasoning
2. Personalized livability engine
3. Urban storytelling mode
4. Scenario comparison engine
5. Climate migration simulation
6. Infrastructure resilience layers
7. Sports/culture urban simulation overlays

---

# Design Philosophy

The project should feel:

* immersive
* premium
* cinematic
* futuristic
* atmospheric
* map-first
* visually intelligent

Avoid:

* generic dashboards
* corporate admin aesthetics
* cluttered enterprise design

The product should feel like:
“a future urban intelligence operating system.”

---

# Important UX Direction

The app should eventually allow:

* zooming into neighborhoods
* inspecting urban cells
* simulating warming futures
* understanding local climate risk
* comparing areas
* asking AI urban questions

Examples:

* “How livable is this area in 2040?”
* “How does +3°C warming affect this district?”
* “Would outdoor football still be viable here?”
* “Which Bangalore neighborhoods remain climate-resilient?”

---

# Current Overall Project State

Current maturity:
early but highly promising frontend GeoAI prototype.

Major achievements already completed:

* modern frontend stack
* animated cinematic UI
* reusable components
* Mapbox integration
* simulated geospatial intelligence
* AI-assisted engineering workflow
* GitHub-connected codebase
* modular architecture direction

The project is now transitioning from:
“visual prototype”
to:
“actual climate simulation platform.”

---

# Extended Project State Summary — Frontend Evolution + Backend Architecture

## Major Evolution Since Initial Prototype

The project has evolved from:

“frontend visual prototype”

toward:

“full-stack GeoAI climate simulation platform architecture.”

The system now includes:

* modular frontend architecture
* frontend ↔ backend communication
* FastAPI backend architecture
* climate simulation API contracts
* scalable GeoAI-oriented backend design
* region-based climate overlays
* comparison workflows
* AI-style urban impact explanations

The project is no longer just:
“Mapbox + React visuals.”

It is now evolving into:
“future urban climate intelligence infrastructure.”

---

# Major Frontend Features Added

## 1. Scenario Comparison Mode

Implemented:

* split-screen synchronized comparison maps
* Scenario A vs Scenario B workflows
* synchronized pan/zoom
* independent scenario controls:
  * year
  * warming level
  * season
  * overlays
* comparison delta calculations:
  * heat increase
  * livability decline
  * outdoor comfort decline
  * flood increase
* dynamic scenario inspection logic:
  * Inspect Scenario A
  * Inspect Scenario B

The intelligence panel now updates dynamically depending on the selected inspected scenario.

Comparison delta is always interpreted as:

Scenario B − Scenario A

---

# 2. Regional Climate Overlay System

Several overlay approaches were explored:

### Rejected approaches

* atmospheric globe haze
* square climate grids
* floating radial heat blobs
* full-globe polygon overlays

These approaches were rejected because:

* they did not feel geographically believable
* overlays appeared detached from land
* they degraded map performance
* they looked visually decorative instead of data-driven

### Final frontend direction adopted

The system now uses:

“searched-region climate overlays.”

Current behavior:

* overlays only appear after searching/selecting a location
* overlays are clipped to simulated regional boundaries
* overlays respond to:
  * warming level
  * year
  * season
  * overlay type

Overlay types:

* Heat Risk
* Flood Risk
* Outdoor Comfort
* Livability Stress

Known cities map to simulated regions:

* Istanbul → Marmara region
* Mumbai → Maharashtra coastal region
* Bangalore → Karnataka region
* Madrid → central Spain region
* Manchester → Greater Manchester region

Unknown locations trigger:

“Region Extrapolation Mode.”

---

# 3. Regional Mapping System

Added:

## Regional Mapping intelligence section

Displays:

* Input location
* Mapped region
* Climate zone
* Extrapolation confidence
* Nearest climate grid cell
* Boundary source

The frontend now mimics future backend architecture:

search query
→ mapped region
→ climate zone
→ climate cell
→ simulated climate surface

---

# 4. Human Impact Translation Layer

Added AI-style narrative explanations translating:

“scientific climate metrics”

into:

“human urban/lifestyle impacts.”

Examples include:

* commute discomfort
* nighttime heat retention
* outdoor work exposure
* football/playability effects
* outdoor comfort degradation
* public-space usability

This became one of the major product differentiation layers.

---

# 5. Seasonal Simulation System

Added:

* Annual Average
* Summer
* Monsoon/Wet Season
* Winter
* Transitional Season

Season now affects:

* heat intensity
* flood exposure
* comfort scores
* overlay patterns
* human impact explanations

---

# 6. Time-of-Day System

Added:

* Morning
* Afternoon
* Night
* Peak Heat

Time of day now influences:

* heat stress
* nighttime recovery
* overlay intensity
* human experience narratives

---

# 7. Urban Cell Inspector System

Added:

## Local Urban Cell simulation

Users can inspect local regions/cells.

The system simulates:

* urban density
* surface type
* heat-island modifiers
* flood modifiers
* green-buffered zones
* coastal exposure

The same selected urban cell applies consistently across:

* Scenario A
* Scenario B

---

# 8. Demo Tour Mode

Implemented:

## Guided Demo Tour

Automatically demonstrates:

* Mumbai heat risk
* Istanbul scenario comparison
* Bangalore monsoon flood scenario
* Manchester outdoor comfort

Tour behavior:

* flies the map
* changes overlays
* updates scenarios
* opens relevant tabs
* updates intelligence panel
* shows cinematic explanation states

This significantly improved:

* demo readiness
* presentation quality
* portfolio usability

---

# 9. Intelligence Panel Refactor

The right panel was reorganized into tabs:

* Overview
* Impact
* Regional Mapping
* Comparison
* Technical

This solved:

* excessive scrolling
* crowded UI
* poor information hierarchy

Comparison tab visibility is now tied to:

Comparison Mode = ON

---

# Frontend Architecture Improvements

## 1. API Layer Refactor

Previously:

* simulation logic lived directly inside React components

Now:

simulation logic is abstracted into:

/frontend/lib/api/

Added:

* searchLocation()
* getScenarioScore()
* compareScenarios()
* getRegionBoundary()
* getHumanImpactExplanation()

Initially these returned simulated local data.

Purpose:

“prepare frontend for real backend integration.”

---

# 2. Monorepo Architecture

Project restructured into:

/frontend
/backend
/docs

Frontend responsibilities:

* Next.js
* Mapbox rendering
* UI
* overlays
* interaction
* comparison workflows

Backend responsibilities:

* FastAPI
* API routes
* climate simulation logic
* future geospatial processing
* future ML/AI integration

---

# Backend Architecture Added

## Backend Stack

Selected:

FastAPI

instead of Spring Boot because the long-term product direction includes:

* geospatial processing
* climate analytics
* raster operations
* ML pipelines
* AI/LLM integration
* scientific computing workflows

Python ecosystem advantages:

* GeoPandas
* Rasterio
* Shapely
* xarray
* ML tooling
* AI tooling

---

# Current Backend Structure

/backend/app
  /api/routes
  /services
  /models
  /db
  main.py

---

# 1. FastAPI App

Implemented:

backend/app/main.py

Contains:

* FastAPI initialization
* route registration
* CORS configuration

---

# 2. API Routes

Added routes:

GET /health

GET /api/search

POST /api/scenario/score

POST /api/scenario/compare

GET /api/region-boundary

Swagger docs available at:

http://127.0.0.1:8000/docs

---

# 3. Service Layer

Added:

/backend/app/services/simulation.py

Contains:

* simulated climate scoring
* comparison calculations
* regional mapping logic
* narrative generation helpers

This separates:

“business logic”

from:

“API route definitions.”

---

# 4. Pydantic Schemas

Added:

/backend/app/models/schemas.py

Used for:

* request validation
* response validation
* API contracts
* automatic Swagger documentation generation

This introduced:

422 validation handling

for malformed request payloads.

---

# Frontend ↔ Backend Integration

Frontend now communicates with backend using:

fetch()

via:

NEXT_PUBLIC_API_BASE_URL

Added:

/frontend/.env.local

Example:

NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000

---

# Backend Integration Changes

Frontend now:

* searches via backend
* loads region boundaries via backend
* loads scenario scores via backend
* loads comparison metrics via backend

Added loading states:

* Searching...
* Loading scenario...
* Generating explanation...

Added backend error handling:

* fallback UI messages
* no hard crashes on API failure

---

# CORS Handling

Backend configured to allow frontend origins:

* http://localhost:3000
* http://127.0.0.1:3000

and later:

* 3001

when Next.js used an alternate development port.

---

# Current Overall Architecture

The system now looks like:

Browser
↓
Next.js Frontend
↓
Frontend API Client Layer
↓
FastAPI Backend
↓
Simulation Services
↓
(Future PostGIS + Climate Data + AI Layer)

---

# Important Architectural Shift

The project has transitioned from:

“frontend-only visual experimentation”

to:

“full-stack climate intelligence platform architecture.”

The focus is now:

* API contracts
* scalable simulation systems
* future geospatial integration
* future ML integration
* future climate-data pipelines
* AI explanation infrastructure

---

# Planned Next Backend Stages

## Phase 1

Replace mock scoring with:

* deterministic climate formulas

## Phase 2

Real geocoding:

* Mapbox Geocoding API
* Nominatim/OpenStreetMap

## Phase 3

Real administrative boundaries:

* GeoJSON boundaries
* GADM/OSM datasets

## Phase 4

PostGIS integration:

* climate cells
* spatial queries
* polygon intersections
* region mapping

## Phase 5

Real climate datasets:

* heat anomaly layers
* flood layers
* wet bulb projections
* vegetation indices
* seasonal projections

## Phase 6

AI reasoning layer:

* LLM-generated urban climate explanations
* climate storytelling
* personalized livability narratives
* urban simulation reasoning

---

# Current Overall State

Current maturity:

“full-stack GeoAI climate simulation MVP architecture.”

The system now includes:

* cinematic frontend
* comparison workflows
* regional climate overlays
* AI-style explanation systems
* FastAPI backend
* modular architecture
* API-driven frontend
* future-ready geospatial structure
* future ML/GeoAI integration direction

The project is evolving toward:

“future urban climate intelligence operating system.”
