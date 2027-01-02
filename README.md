# Future Cities AI 🌍
### Urban Climate Adaptation & Geospatial Intelligence Platform

**Understanding how cities experience climate stress — and helping identify where adaptation matters most.**

Future Cities AI is a geospatial urban climate intelligence platform that combines satellite observations, environmental datasets, population exposure, climate projections, and urban infrastructure data to understand neighbourhood-level climate vulnerability.

Starting with Bengaluru, the platform enables users to explore urban heat patterns, investigate the physical and environmental characteristics that distinguish neighbourhoods, compare administrative areas, and screen potential climate adaptation interventions.

Rather than presenting isolated climate scores, Future Cities AI aims to explain **why different urban areas experience different environmental conditions, who may be exposed, and what adaptation measures deserve further investigation.**

---

## 1. Project Overview

Cities experience climate change unevenly. Urban morphology, vegetation, land cover, population distribution, infrastructure, and local environmental conditions all influence how neighbourhoods experience climate-related stress.

However, these datasets are often fragmented across different sources, spatial resolutions, and analytical tools.

Future Cities AI brings these sources together through a common geospatial intelligence platform.

### Core capabilities

- **Urban Heat Intelligence:** Explore historical daytime and nighttime land-surface temperature patterns using Landsat and VIIRS satellite observations.
- **Urban Attribute Intelligence:** Understand differences in building coverage, built-up land, vegetation, water, road morphology, terrain, and population density.
- **Neighbourhood Comparison:** Compare wards across physical, environmental, thermal, vulnerability, and accessibility dimensions.
- **Climate Scenario Analysis:** Examine future regional climate conditions under different CMIP6 emissions pathways.
- **Vulnerability Screening:** Combine heat hazard, population exposure, sensitivity, and adaptive-capacity indicators.
- **Spatial Analysis:** Identify spatial clusters, local outliers, and statistically significant patterns in urban heat.
- **Adaptation Intelligence:** Screen potential interventions based on suitability, confidence, and feasibility.
- **Climate Advisor:** Query structured geospatial evidence and curated climate research through a grounded AI assistant.

### Geographic scope

The initial implementation focuses on Bengaluru and its surrounding metropolitan region:

- 4,752 H3 resolution-8 analytical cells.
- 369 Greater Bengaluru Area municipal wards.
- 5 municipal corporations.
- Wider administrative coverage including municipalities, gram panchayats, villages, and taluks.

The architecture is designed around reusable spatial datasets and services, allowing future expansion to additional urban regions.

---

## 2. Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 16, React, TypeScript, Tailwind CSS |
| Geospatial Visualisation | Mapbox GL JS, SVG-based choropleths |
| Backend | Python 3.12, FastAPI, Pydantic |
| Spatial Processing | H3, GeoPandas, Shapely, PyProj, Rasterio |
| Spatial Database | PostgreSQL 16, PostGIS 3.4, SQLAlchemy, GeoAlchemy2 |
| Network Analysis | OSMnx, NetworkX |
| Data Processing | NumPy, Pandas, PyArrow, SciPy |
| Machine Learning | Scikit-learn, CatBoost |
| Satellite Data | Landsat 8/9, NASA VIIRS |
| Environmental Data | ESA WorldCover, WorldPop, Copernicus DEM |
| Climate Data | WorldClim CMIP6 |
| Air Quality | Copernicus Atmosphere Monitoring Service (CAMS) |
| Weather | Open-Meteo |
| AI / RAG | Gemini-first architecture, embeddings, hybrid retrieval |

---

## 3. System Architecture

The application follows a modular frontend-backend architecture.

```text
                         ┌─────────────────────────┐
                         │       Next.js UI        │
                         │                         │
                         │  Overview               │
                         │  Explore                │
                         │  Neighbourhood Dossier  │
                         │  Ward Comparison        │
                         │  Insights               │
                         │  Climate Advisor        │
                         └────────────┬────────────┘
                                      │
                                      ▼
                         ┌─────────────────────────┐
                         │       FastAPI           │
                         │                         │
                         │  Urban Intelligence     │
                         │  Climate Services       │
                         │  Vulnerability APIs     │
                         │  Spatial Analysis       │
                         │  Adaptation Screening   │
                         │  Advisor / RAG          │
                         └────────────┬────────────┘
                                      │
                    ┌─────────────────┼──────────────────┐
                    ▼                 ▼                  ▼
             ┌────────────┐   ┌──────────────┐   ┌──────────────┐
             │ H3 / Local │   │ PostgreSQL / │   │ External     │
             │ Data Assets│   │ PostGIS      │   │ Data Sources │
             └────────────┘   └──────────────┘   └──────────────┘
                    │                 │                  │
                    ▼                 ▼                  ▼
              Parquet /          Spatial            Satellite /
              GeoJSON             Queries             Climate /
                                                       Environment
```

### Spatial data architecture

H3 is used as the common analytical grid for joining environmental, population, climate, and satellite-derived datasets.

PostGIS provides indexed spatial storage and querying for:

- Administrative boundaries.
- H3 geometries.
- Infrastructure locations.
- Point-in-polygon resolution.
- Proximity and spatial aggregation queries.

The implementation retains Python-based spatial processing and local-file fallbacks. PostGIS is particularly useful for more complex, concurrent, and larger-scale spatial workloads.

---

## 4. Data Sources & Scientific Pipelines

The platform integrates multiple publicly available environmental and geospatial datasets.

| Dataset | Native Resolution | Application |
|---|---|---|
| ESA WorldCover 2021 | 10m | Land-cover classification, vegetation, built-up and water fractions |
| WorldPop 2020 | ~100m | Population density and exposure context |
| Landsat 8/9 C2 L2 | ~100m native thermal | Historical daytime land-surface temperature |
| NASA VIIRS VNP21A2 | ~926.6m | Historical daytime and nighttime land-surface temperature |
| WorldClim CMIP6 | ~4.5km | Future regional climate scenarios |
| Copernicus DEM GLO-30 | 30m | Elevation and terrain characteristics |
| OpenStreetMap | Variable | Roads, buildings, parks, healthcare, and walking networks |
| CAMS | Regional grid | Modelled air-quality context |
| Open-Meteo | Model-dependent | Current weather context |

### 4.1 Land-cover intelligence

ESA WorldCover 2021 is processed using full-polygon, windowed raster aggregation.

The pipeline extracts:

- Tree-cover fraction.
- Built-up fraction.
- Cropland fraction.
- Grassland fraction.
- Shrubland fraction.
- Bare-land fraction.
- Water fraction.
- Other land-cover fractions.

Tree cover is explicitly separated from other forms of green land cover rather than treating cropland, grassland, and shrubland as equivalent to tree canopy.

### 4.2 Population exposure

WorldPop 2020 provides population-density estimates aggregated onto the H3 grid.

Population density is represented in people per square kilometre, with missing observations preserved rather than silently converted to zero.

### 4.3 Landsat historical surface temperature

The Landsat 8/9 Collection 2 Level-2 `ST_B10` pipeline:

- Discovers scenes using Microsoft Planetary Computer STAC.
- Streams Bengaluru-specific windows from Cloud Optimized GeoTIFFs.
- Applies official USGS surface-temperature scaling.
- Performs cloud, quality, and physical-range filtering.
- Aggregates observations onto H3 cells.
- Produces scene-relative daytime surface-temperature anomalies.

The 2021–2025 harvest produced:

- 79,997 observations.
- 4,738 unique H3 r8 cells.
- 19 accepted Landsat scenes.

The primary Track B variable, `delta_lst_median_c`, represents daytime surface-temperature anomaly relative to the Bengaluru terrestrial median.

It is not absolute temperature and should not be interpreted as air temperature or human thermal comfort.

### 4.4 VIIRS historical heat intelligence

NASA Suomi-NPP VIIRS `VNP21A2.002` provides eight-day land-surface temperature composites.

The Bengaluru pipeline processes 229 composites covering 2021–2025.

It supports:

- Historical daytime LST.
- Historical nighttime LST.
- Day-night temperature comparisons.
- Seasonal analysis.
- Ward-level aggregation.
- Spatial heat cluster analysis.

The native pixel size is approximately 926.6m. Multiple H3 cells may inherit the same VIIRS pixel value, so the H3 grid must not be interpreted as independent satellite observations at H3 resolution.

### 4.5 Future climate scenarios

WorldClim v2.1 CMIP6 data provides regional climate projections under different Shared Socioeconomic Pathways:

- SSP1-2.6
- SSP2-4.5
- SSP3-7.0
- SSP5-8.5

These projections help explore how regional climate conditions may evolve under different emissions pathways.

The source resolution is approximately 2.5 arc-minutes (~4.5km). Assigning these values to wards or H3 cells does not create neighbourhood-scale climate projections.

---

## 5. Urban Attribute Intelligence

A central feature of Future Cities AI is the ability to investigate **why two neighbourhoods differ**, rather than simply comparing their final vulnerability scores.

The Urban Attribute Intelligence module builds ward-level profiles across multiple dimensions.

### Urban morphology

- Building footprint coverage, where available.
- Built-up land-cover fraction.
- Road-length density.
- Street-intersection density.

### Natural environment

- Tree-cover fraction.
- Surface-water fraction.
- Bare-land fraction.
- Cropland and other land-cover fractions.

### Terrain and population

- Elevation.
- Terrain slope.
- Population density.
- Population exposure context.

### Thermal context

- Landsat daytime scene-relative ΔLST.
- VIIRS daytime LST.
- VIIRS nighttime LST.
- Day-night surface-temperature differences.

### Vulnerability and accessibility

- Heat hazard.
- Population exposure.
- Heat sensitivity.
- Adaptive-capacity deficit.
- Green/blue cooling context.
- Walking-network and amenity accessibility.

The ward comparison experience allows users to inspect differences in these attributes, including their values, units, source vintages, and relative differences.

---

## 6. Vulnerability & Adaptation Priority

The platform implements a multi-dimensional vulnerability and adaptation-priority framework.

The Stage 7 composite uses four components:

| Component | Meaning |
|---|---|
| H — Heat Hazard | Climate-related heat hazard context |
| E — Exposure | Population exposure |
| S — Sensitivity | Population and environmental sensitivity |
| A — Adaptive Capacity Deficit | Deficit in cooling and accessibility capacity |

The existing composite uses equal weighting:

```text
Adaptation Priority Index = 0.25H + 0.25E + 0.25S + 0.25A
```

The framework is designed to distinguish between the presence of a hazard and the ability of a neighbourhood to cope with it.

### Important interpretation

- Heat hazard, vulnerability context, and adaptation priority are distinct concepts.
- Categories use fixed absolute score bands rather than percentile rankings.
- Rank #1 represents the highest adaptation priority.
- Missing and partially available evidence is surfaced explicitly.
- A high score is a screening indicator, not a validated prediction of future health impacts.

---

## 7. Spatial Heat Intelligence

The platform goes beyond visualising heat maps by examining spatial relationships between wards.

### Global Moran's I

Global spatial autocorrelation is used to investigate whether similar heat values tend to cluster geographically.

The analysis includes:

- Moran's I.
- Z-scores.
- Permutation p-values.
- Benjamini-Hochberg FDR-adjusted q-values.
- Sample sizes.

### Local Indicators of Spatial Association (LISA)

Local spatial analysis classifies wards into:

| Cluster | Interpretation |
|---|---|
| High–High (HH) | High-value ward surrounded by high-value neighbours |
| Low–Low (LL) | Low-value ward surrounded by low-value neighbours |
| High–Low (HL) | High-value ward surrounded by low-value neighbours |
| Low–High (LH) | Low-value ward surrounded by high-value neighbours |
| Not Significant (NS) | No statistically significant local association |

Separate daytime and nighttime VIIRS LST analyses are available through an interactive 369-ward choropleth.

### Spatially robust attribute analysis

The platform also investigates relationships between urban attributes and surface temperature using:

- Pearson correlation.
- Spearman rank correlation.
- Urban/peri-urban stratification.
- Spatial block bootstrap confidence intervals.
- Multiple-testing correction.
- Raw and trimmed correlation estimates.

These methods help account for spatial dependence and heterogeneous urban contexts.

They remain observational analyses and do not establish causal cooling effects.

---

## 8. Adaptation Intervention Intelligence

The intervention-screening module evaluates potential adaptation options using ward-level context.

It currently supports ten intervention types and distinguishes between:

- **Suitability:** How well an intervention aligns with the available ward evidence.
- **Confidence:** How strongly the available evidence supports the screening result.
- **Feasibility:** A preliminary assessment of implementation constraints.

The module is intended to help users identify interventions for further investigation.

It does not currently estimate validated intervention-specific cooling effects, avoided mortality, implementation costs, or financial returns.

---

## 9. PostGIS Spatial Intelligence

The PostGIS implementation adds a persistent, indexed spatial foundation.

### Implemented capabilities

- Administrative geometry storage.
- H3 geometry storage.
- GiST spatial indexes.
- Point-in-polygon resolution.
- PostGIS/Python resolver parity.
- Infrastructure point storage.
- Radius-based facility searches.
- Nearest-facility queries.
- Administrative-area infrastructure summaries.

The infrastructure inventory contains 5,861 deduplicated park, healthcare, and monitoring-station records.

Proximity APIs use geodesic straight-line distance. Walking-network accessibility remains a separate NetworkX-based capability.

---

## 10. Climate Advisor

Future Cities AI includes a Gemini-first Retrieval-Augmented Generation (RAG) climate Advisor.

The Advisor combines:

- Structured ward and H3 evidence.
- Curated climate policy and research material.
- Local embedding-based retrieval.
- Hybrid lexical/vector reranking.
- Contextual LLM synthesis.

The objective is to make the platform's underlying geospatial evidence easier to interrogate.

The Advisor is designed to preserve scientific qualifications, identify insufficient evidence, and avoid presenting correlations as causal explanations.

---

## 11. Offline Machine Learning Research

An offline ML pipeline was developed to investigate whether urban environmental attributes can explain spatial variation in Landsat daytime surface-temperature anomalies.

### Models

- Ridge Regression.
- CatBoost Regressor.

### Feature set

Eight core features:

- Tree-cover fraction.
- Built-up fraction.
- Cropland fraction.
- Grassland fraction.
- Shrubland fraction.
- Bare-land fraction.
- Water fraction.
- Log-transformed population density.

### Validation

The evaluation framework includes:

- Spatially grouped H3 parent-r5 cross-validation.
- Buffered spatial validation.
- Combined 2025 spatio-temporal holdout.
- Nested hyperparameter optimisation.

### Selected results

| Evaluation | Zero Baseline RMSE | Ridge RMSE | CatBoost RMSE |
|---|---:|---:|---:|
| Buffered spatial r5 | 2.8149°C | 2.2530°C | 2.2390°C |
| Combined 2025 spatio-temporal | 2.3928°C | 2.1798°C | 2.1656°C |

Ridge and CatBoost are effectively tied, and the out-of-time performance remains modest.

**The ML pipeline is research-only and is not integrated into production vulnerability or heat-scoring APIs.**

This distinction is important: the platform does not claim to have a validated neighbourhood-scale predictive heat model.

---

## 12. Development Roadmap & Implementation Status

| Stage | Scope | Status |
|---|---|---|
| 1 | H3 grid, environmental aggregation, Landsat LST pipeline | Complete |
| 2 | ML feature engineering, spatial validation, model optimisation | Complete — offline research |
| 3 | Walking-network accessibility and amenity analysis | Complete |
| 4 | Climate Advisor and RAG foundation | Complete |
| 5 | Map and geospatial UX improvements | Complete |
| 6 | GBA wards, corporations, and administrative integration | Complete |
| 7 | Vulnerability and adaptation-priority framework | Complete |
| 8 | Adaptation intervention intelligence | Complete |
| 9 | Advisor integration with structured evidence | Complete |
| 10 | Performance and production-readiness improvements | Complete |
| 12 | Metropolitan geographies, air-quality context, and integrated adaptation intelligence | Complete |
| 13 | VIIRS historical heat intelligence | Complete |
| 14 | PostGIS spatial intelligence | Complete |
| 15 | Urban attribute intelligence and ward comparison | Complete |
| 16 | Spatial autocorrelation, LISA, and spatially robust analysis | Complete |
| 17 | Data integrity, ranking validation, and product-quality audit | Complete |

### Latest verification

The Stage 15–17 audit reported:

- Backend regression tests: **69/69 passed**.
- Frontend tests: **93/93 passed**.
- Next.js production build: **Passed**.
- Ward dossier and comparison consistency checks: **23/23 rows matched** in the audited ward pair.
- WorldPop aggregation checks: **7 wards audited**, with matching manual and API values.
- Browser QA: Ward dossier, ward comparison, and GBA LISA choropleth verified.
- No browser console errors or failed HTTP requests in the reported QA run.

---

## 13. Scientific Limitations & Responsible Interpretation

Scientific transparency is a core design principle of this project.

The following distinctions are important when interpreting its outputs:

1. **Land-surface temperature is not air temperature.** Landsat and VIIRS measure radiometric surface temperature, not 2m air temperature or UTCI.
2. **Scene-relative anomalies are not absolute temperatures.** Landsat Track B ΔLST is calculated relative to the scene's Bengaluru terrestrial median.
3. **Climate projections are not deterministic forecasts.** CMIP6 data represents regional scenario-based climate information.
4. **H3 does not increase source resolution.** Spatially assigning coarse datasets to H3 cells does not create additional observations.
5. **Satellite observations are not independent at H3 resolution.** Multiple H3 cells may share the same native VIIRS pixel.
6. **Small administrative areas require caution.** Wards smaller than source pixels are affected by spatial-support limitations.
7. **Correlation does not imply causation.** Spatial correlations and LISA classifications do not prove that changing an urban attribute will produce a specified temperature reduction.
8. **WorldCover built-up fraction is not detailed building morphology.** It does not provide building height, volume, or construction material.
9. **Population data has a source vintage.** WorldPop 2020 should not be interpreted as a current population estimate.
10. **CAMS is not street-level monitoring.** Regional modelled air-quality values are not equivalent to official monitoring-station observations.
11. **Accessibility is a proxy.** Facility proximity does not fully capture adaptive capacity or access to services.
12. **Intervention screening is not engineering validation.** No unsupported cooling, mortality, or financial-impact estimates are produced.

---

## 14. Current Limitations & Future Directions

Potential next development areas include:

- Improving the urban morphology feature set with richer building-height and building-footprint data.
- Incorporating scene-matched Landsat optical indices such as NDVI, NDBI, and NDWI.
- Expanding temporal coverage of land-cover and population datasets.
- Improving out-of-space and out-of-time ML generalisation.
- Investigating more detailed urban heat mechanisms.
- Integrating additional validated flood, water-stress, and environmental-risk datasets.
- Developing more rigorous intervention-impact estimation frameworks.
- Extending the platform to additional cities.
- Building decision-oriented workflows for municipal and infrastructure stakeholders.

The immediate product priority is to strengthen evidence-led ward comparisons and demonstrate how differences in urban form, environmental conditions, thermal patterns, and population exposure translate into different adaptation priorities.

---

## 15. Repository Structure

```text
future-cities-ai/
│
├── README.md
├── PROJECT_CONTEXT.md
├── IMPLEMENTATION_STATUS.md
├── AGENTS.md
├── docker-compose.yml
│
├── frontend/
│   ├── app/
│   ├── components/
│   └── lib/
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   │   └── routes/
│   │   ├── db/
│   │   ├── models/
│   │   └── services/
│   │
│   ├── data/
│   │   ├── cache/
│   │   ├── deployment/
│   │   └── boundaries/
│   │
│   ├── scripts/
│   └── tests/
│
└── docs/
    └── stage-specific implementation and audit reports
```

Large raw satellite downloads and local caches are generally excluded from version control. Packaged deployment assets are maintained separately.

---

## 16. Getting Started

### Prerequisites

- Python 3.12
- Node.js and npm
- PostgreSQL 16 / PostGIS 3.4 (optional, depending on the features being used)
- Git

### Clone the repository

```bash
git clone <YOUR_REPOSITORY_URL>
cd future-cities-ai
```

### Backend setup

```powershell
cd backend

python -m venv .venv
.\.venv\Scripts\activate

pip install -r requirements.txt

copy .env.example .env

uvicorn app.main:app --reload
```

The API should be available at:

```text
http://localhost:8000
```

FastAPI documentation:

```text
http://localhost:8000/docs
```

### Frontend setup

Open a separate terminal:

```bash
cd frontend

npm install
npm run dev
```

The frontend should be available at:

```text
http://localhost:3000
```

### Optional PostGIS setup

From the repository root:

```bash
docker compose up -d
```

Refer to `.env.example` and the repository configuration for database connection settings.

### Testing

Backend tests:

```powershell
cd backend
python -m unittest discover -s tests -v
```

Frontend tests:

```bash
cd frontend
npm test
```

Use the repository's configured test scripts if the test command differs.

**Note:** Some features depend on packaged data assets, optional database services, or external API credentials. Check the relevant configuration and data setup instructions before running the full application.

---

## 17. Project Philosophy

Future Cities AI is built around three principles:

**1. Spatial context matters.**  
Climate risk is not uniform across a city. Neighbourhood morphology, land cover, population distribution, and infrastructure influence how environmental conditions vary.

**2. Explainability matters as much as prediction.**  
A useful climate intelligence platform should explain the attributes and evidence behind a result, not simply display a score.

**3. Scientific integrity matters.**  
Data resolution, source vintage, uncertainty, missingness, and methodological limitations must remain visible throughout the analytical pipeline.

The long-term vision is to build a scalable geospatial intelligence platform that helps cities and infrastructure stakeholders move from fragmented environmental data towards more informed, evidence-based climate adaptation decisions.

---

**Future Cities AI**  
*Mapping urban climate vulnerability. Understanding why places differ. Supporting better adaptation decisions.*


**Latest Work**
1) UI Done
