"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import MapboxView from "@/components/MapboxView";
import MapSearchScenarioBar from "@/components/explore/MapSearchScenarioBar";
import MapLayerDock, {
  type MetroAdminOverlayStatus,
} from "@/components/explore/MapLayerDock";
import AdminReferenceCard from "@/components/explore/AdminReferenceCard";
import BasemapSwitcher from "@/components/explore/BasemapSwitcher";
import CellContextDrawer from "@/components/explore/CellContextDrawer";
import WardContextDrawer from "@/components/explore/WardContextDrawer";
import {
  DEFAULT_CONTEXT_OVERLAYS,
  METRO_ADMIN_LEVEL_TO_OVERLAY,
  METRO_ADMIN_OVERLAY_TO_LEVEL,
  isLayerCompatibleWithGeography,
  selectPrimaryAnalyticalLayer,
  type BasemapMode,
  type ContextOverlayKey,
  type MapContextOverlayState,
  type MetroAdminOverlayKey,
} from "@/components/map/mapLayerRegistry";
import { useScenario } from "@/lib/scenario/ScenarioContext";
import {
  monthToSeason,
  resolveClimateModelParam,
  sspToWarming,
} from "@/lib/scenario/scenarioConfig";
import {
  getUrbanVulnerability,
  type UrbanH3LayerKey,
  type UrbanVulnerabilityResponse,
} from "@/lib/api/mockClient";
import { knownCityNodes } from "@/lib/api/mockData";
import {
  buildAdaptationPriorityGeoJson,
  buildWardChoroplethGeoJson,
  fetchAdaptationPriorityWardDetail,
  fetchAdaptationPriorityWards,
  fetchCurrentEnvironment,
  fetchUrbanAccessibilityGridScores,
  fetchUrbanClimateDeployment,
  fetchUrbanGrid,
  fetchUrbanLstModels,
  fetchUrbanLstPredictions,
  fetchUrbanVulnerabilityGridScores,
  fetchUrbanWardBoundaries,
  fetchUrbanWardDetail,
  fetchUrbanWardGridScores,
  fetchWardInterventions,
  findContainingWardUid,
  getAdminBoundaries,
  getAirQualityOverview,
  getHistoricalHeatGridScores,
  getHistoricalHeatWardScores,
  indexAccessibilityGridScoresByH3,
  indexLstPredictionsByH3,
  indexVulnerabilityGridScoresByH3,
  indexWardGridScoresByUid,
  isIntentionalAbortError,
  type AdaptationPriorityWardsResponse,
  type AdminBoundariesResponse,
  type AdminUnitProperties,
  type AirQualityOverviewResponse,
  type BengaluruSearchResultType,
  type GbaCorporationName,
  type HistoricalHeatGridScoresResponse,
  type HistoricalHeatWardScoresResponse,
  type LiveEnvironmentCurrentResponse,
  type MetroAdminLevelKey,
  type ViirsSeasonKey,
  type UrbanAccessibilityGridScoresResponse,
  type UrbanClimateResponse,
  type UrbanGridCell,
  type UrbanLstModelsMetadataResponse,
  type UrbanLstPredictionResponse,
  type UrbanVulnerabilityGridScoresResponse,
  type UrbanWardBoundariesResponse,
  type UrbanWardDetailResponse,
  type UrbanWardGridScoresResponse,
  type WardAdaptationPriorityDetailResponse,
  type WardInterventionsResponse,
} from "@/lib/api";

const BENGALURU_CITY =
  knownCityNodes.find((c) => c.name.toLowerCase().includes("bangalore")) ??
  knownCityNodes[0];

export default function ExploreWorkspace() {
  const searchParams = useSearchParams();
  const initialCellParam = searchParams.get("cell");
  const initialGeographyParam = searchParams.get("geography");
  const initialAdminParam = searchParams.get("admin");
  const { scenario, setScenario } = useScenario();

  const [selectedNeighbourhood, setSelectedNeighbourhood] =
    useState("Bengaluru");
  const [searchTarget, setSearchTarget] = useState<{
    name: string;
    lat: number;
    lon: number;
    zoom?: number;
    requestId: number;
  } | null>(null);
  const [searchMatchNote, setSearchMatchNote] = useState<string | null>(null);
  const [h3Resolution, setH3Resolution] = useState<number>(8);
  const [activeLayer, setActiveLayer] = useState<UrbanH3LayerKey>(
    "predicted_lst_anomaly",
  );
  const [viirsSeason, setViirsSeason] = useState<ViirsSeasonKey>("all");
  const [viirsYear, setViirsYear] = useState<number | null>(null);
  const [viirsGridScores, setViirsGridScores] =
    useState<HistoricalHeatGridScoresResponse | null>(null);
  const [viirsWardScores, setViirsWardScores] =
    useState<HistoricalHeatWardScoresResponse | null>(null);
  const [viirsLoading, setViirsLoading] = useState(false);
  const [opacity, setOpacity] = useState<number>(0.68);
  const [basemapMode, setBasemapMode] = useState<BasemapMode>("dark");
  const [contextOverlays, setContextOverlays] =
    useState<MapContextOverlayState>(() => {
      const base = { ...DEFAULT_CONTEXT_OVERLAYS };
      if (initialAdminParam) {
        const requested = new Set(
          initialAdminParam
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
        );
        (
          Object.keys(METRO_ADMIN_LEVEL_TO_OVERLAY) as MetroAdminLevelKey[]
        ).forEach((lvl) => {
          if (requested.has(lvl)) {
            base[METRO_ADMIN_LEVEL_TO_OVERLAY[lvl]] = true;
          }
        });
      }
      return base;
    });
  const [metroAdminBoundaries, setMetroAdminBoundaries] = useState<
    Partial<Record<MetroAdminLevelKey, AdminBoundariesResponse>>
  >({});
  const [metroAdminStatus, setMetroAdminStatus] = useState<
    Partial<Record<MetroAdminLevelKey, MetroAdminOverlayStatus>>
  >({});
  const [selectedAdminUnit, setSelectedAdminUnit] =
    useState<AdminUnitProperties | null>(null);
  const [airQualityOverview, setAirQualityOverview] =
    useState<AirQualityOverviewResponse | null>(null);

  const [vulnResponse, setVulnResponse] =
    useState<UrbanVulnerabilityResponse | null>(null);
  const [vulnLoading, setVulnLoading] = useState(false);

  const [lstModels, setLstModels] =
    useState<UrbanLstModelsMetadataResponse | null>(null);
  const [urbanGridCells, setUrbanGridCells] = useState<UrbanGridCell[]>([]);
  const [lstResponse, setLstResponse] =
    useState<UrbanLstPredictionResponse | null>(null);
  const [lstLoading, setLstLoading] = useState(false);
  const [lstError, setLstError] = useState<string | null>(null);

  const [lstRetryToken, setLstRetryToken] = useState(0);

  const [climateResponse, setClimateResponse] =
    useState<UrbanClimateResponse | null>(null);
  const [climateLoading, setClimateLoading] = useState(false);
  const [climateError, setClimateError] = useState<string | null>(null);
  const [climateRetryToken, setClimateRetryToken] = useState(0);

  const [vulnGridScores, setVulnGridScores] =
    useState<UrbanVulnerabilityGridScoresResponse | null>(null);
  const [vulnGridScoresLoading, setVulnGridScoresLoading] = useState(false);
  const [vulnGridScoresError, setVulnGridScoresError] = useState<string | null>(
    null,
  );
  const [vulnGridRetryToken, setVulnGridRetryToken] = useState(0);

  const [accessibilityResponse, setAccessibilityResponse] =
    useState<UrbanAccessibilityGridScoresResponse | null>(null);
  const [accessibilityLoading, setAccessibilityLoading] = useState(false);
  const [accessibilityError, setAccessibilityError] = useState<string | null>(
    null,
  );
  const [accessibilityRetryToken, setAccessibilityRetryToken] = useState(0);

  const [selectedCellId, setSelectedCellId] = useState<string | null>(
    initialCellParam,
  );
  const [geographyMode, setGeographyMode] = useState<"h3" | "wards">(
    initialGeographyParam === "wards" ? "wards" : "h3",
  );
  const [corporationFilter, setCorporationFilter] =
    useState<GbaCorporationName | null>(null);
  const [selectedWardUid, setSelectedWardUid] = useState<string | null>(null);

  const [wardBoundaries, setWardBoundaries] =
    useState<UrbanWardBoundariesResponse | null>(null);
  const [wardBoundariesLoading, setWardBoundariesLoading] = useState(false);
  const [wardBoundariesError, setWardBoundariesError] = useState<string | null>(
    null,
  );
  const [wardBoundariesRetryToken, setWardBoundariesRetryToken] = useState(0);

  const [wardAdaptationPriority, setWardAdaptationPriority] =
    useState<AdaptationPriorityWardsResponse | null>(null);
  const [wardAdaptationPriorityLoading, setWardAdaptationPriorityLoading] =
    useState(false);
  const [wardAdaptationPriorityError, setWardAdaptationPriorityError] =
    useState<string | null>(null);
  const [wardPriorityDetail, setWardPriorityDetail] =
    useState<WardAdaptationPriorityDetailResponse | null>(null);
  const [wardPriorityDetailLoading, setWardPriorityDetailLoading] =
    useState(false);
  const [wardInterventions, setWardInterventions] =
    useState<WardInterventionsResponse | null>(null);
  const [wardInterventionsLoading, setWardInterventionsLoading] =
    useState(false);

  const [wardGridScores, setWardGridScores] =
    useState<UrbanWardGridScoresResponse | null>(null);
  const [wardGridScoresLoading, setWardGridScoresLoading] = useState(false);
  const [wardGridScoresError, setWardGridScoresError] = useState<string | null>(
    null,
  );
  const [wardGridRetryToken, setWardGridRetryToken] = useState(0);

  const [wardDetail, setWardDetail] = useState<UrbanWardDetailResponse | null>(
    null,
  );
  const [wardDetailLoading, setWardDetailLoading] = useState(false);
  const [wardDetailError, setWardDetailError] = useState<string | null>(null);
  const [wardDetailRetryToken, setWardDetailRetryToken] = useState(0);

  const [liveEnv, setLiveEnv] = useState<LiveEnvironmentCurrentResponse | null>(
    null,
  );
  const [liveEnvLoading, setLiveEnvLoading] = useState(false);
  const [liveEnvError, setLiveEnvError] = useState<string | null>(null);

  // 1. Load frozen LST model metadata once
  useEffect(() => {
    let cancelled = false;
    fetchUrbanLstModels()
      .then((meta) => {
        if (!cancelled) setLstModels(meta);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLstError(
            err instanceof Error ? err.message : "Failed to load LST metadata",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // 2. Load legacy H3 cells + vulnerability ONLY for non-r8 resolutions (r6/r7).
  // At canonical H3 r8, all 7 map layers are served exclusively by full-grid endpoints,
  // avoiding the legacy 350-cell /api/urban-vulnerability call and its OSMnx overhead.
  useEffect(() => {
    if (h3Resolution === 8) {
      setVulnResponse(null);
      setVulnLoading(false);
      return;
    }

    let cancelled = false;
    const cellLimit = h3Resolution <= 6 ? 160 : 350;
    setVulnLoading(true);

    getUrbanVulnerability({
      location: selectedNeighbourhood,
      year: scenario.year,
      warming: sspToWarming(scenario.ssp),
      season: monthToSeason(scenario.month),
      h3Resolution,
      limit: cellLimit,
    })
      .then((resp) => {
        if (!cancelled) {
          setVulnResponse(resp.supported ? resp : null);
        }
      })
      .catch(() => {
        if (!cancelled) setVulnResponse(null);
      })
      .finally(() => {
        if (!cancelled) setVulnLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [h3Resolution, selectedNeighbourhood, scenario.year, scenario.ssp, scenario.month]);

  // 3. Load complete Bengaluru H3 r8 grid (4,752 polygons) and all Track B predictions (limit=5000)
  // Decoupled from CMIP6 scenario changes so Track B never refetches on SSP/GCM/period/month edits.
  useEffect(() => {
    let cancelled = false;
    if (h3Resolution !== 8) {
      setUrbanGridCells([]);
      setLstResponse(null);
      setLstError(null);
      setLstLoading(false);
      return;
    }

    const requestOptions = lstRetryToken > 0 ? { bypassCache: true } : undefined;
    setLstLoading(true);
    setLstError(null);
    Promise.all([
      fetchUrbanGrid({ location: "bengaluru", resolution: 8 }, requestOptions),
      fetchUrbanLstPredictions(
        {
          location: "bengaluru",
          track: "track_b_static_v1",
          limit: 5000,
        },
        requestOptions,
      ),
    ])
      .then(([gridResp, lstResp]) => {
        if (!cancelled) {
          setUrbanGridCells(gridResp.supported ? gridResp.cells : []);
          setLstResponse(lstResp);
          if (!gridResp.supported) {
            setLstError("Bengaluru H3 r8 grid is unavailable.");
          }
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setUrbanGridCells([]);
          setLstResponse(null);
          setLstError(
            err instanceof Error
              ? err.message
              : "Track B LST predictions unavailable",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLstLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [h3Resolution, lstRetryToken]);

  // Demand flags for lazy-loading inactive H3 r8 analytical layers (Phase D)
  const needsClimateData =
    (geographyMode === "h3" && activeLayer === "heat_hazard") ||
    Boolean(selectedCellId);
  const needsVulnerabilityData =
    (geographyMode === "h3" &&
      (activeLayer === "composite_heat_vulnerability" ||
        activeLayer === "heat_sensitivity_proxy" ||
        activeLayer === "green_cooling_capacity" ||
        activeLayer === "population_exposure")) ||
    Boolean(selectedCellId);
  const needsAccessibilityData =
    (geographyMode === "h3" &&
      (activeLayer === "network_accessibility" ||
        activeLayer === "park_accessibility" ||
        activeLayer === "healthcare_accessibility" ||
        activeLayer === "street_connectivity")) ||
    Boolean(selectedCellId);

  // 4. Lazy-load CMIP6 deployment projections ONLY when Heat Hazard layer or Cell Drawer needs it
  useEffect(() => {
    if (!needsClimateData) return;
    let cancelled = false;
    const controller = new AbortController();
    const climateLimit = h3Resolution === 8 ? 5000 : h3Resolution <= 6 ? 160 : 1500;
    const requestOptions =
      climateRetryToken > 0
        ? { bypassCache: true, signal: controller.signal }
        : { signal: controller.signal };
    setClimateLoading(true);
    setClimateError(null);
    fetchUrbanClimateDeployment(
      {
        location: "bengaluru",
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
        h3Resolution,
        limit: climateLimit,
      },
      requestOptions,
    )
      .then((resp) => {
        if (!cancelled) {
          if (resp.supported) {
            setClimateResponse(resp);
          } else {
            setClimateResponse(null);
            setClimateError("CMIP6 climate projections unavailable for this selection.");
          }
        }
      })
      .catch((err: unknown) => {
        if (cancelled || controller.signal.aborted || isIntentionalAbortError(err)) return;
        setClimateResponse(null);
        setClimateError(
          err instanceof Error
            ? err.message
            : "Failed to load CMIP6 climate projections",
        );
      })
      .finally(() => {
        if (!cancelled) setClimateLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [needsClimateData, h3Resolution, scenario, climateRetryToken]);

  // 4b. Lazy-load compact full-grid vulnerability scores ONLY when a vulnerability layer or Cell Drawer needs it
  useEffect(() => {
    if (h3Resolution !== 8) {
      setVulnGridScores(null);
      setVulnGridScoresError(null);
      setVulnGridScoresLoading(false);
      return;
    }
    if (!needsVulnerabilityData) return;
    let cancelled = false;
    const controller = new AbortController();
    const requestOptions =
      vulnGridRetryToken > 0
        ? { bypassCache: true, timeoutMs: 45_000, signal: controller.signal }
        : { timeoutMs: 45_000, signal: controller.signal };
    setVulnGridScoresLoading(true);
    setVulnGridScoresError(null);
    fetchUrbanVulnerabilityGridScores(
      {
        location: "bengaluru",
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
        season: monthToSeason(scenario.month),
        h3Resolution: 8,
        limit: 5000,
      },
      requestOptions,
    )
      .then((resp) => {
        if (!cancelled) {
          if (resp.supported) {
            setVulnGridScores(resp);
          } else {
            setVulnGridScores(null);
            setVulnGridScoresError("Vulnerability grid scores unavailable.");
          }
        }
      })
      .catch((err: unknown) => {
        if (cancelled || controller.signal.aborted || isIntentionalAbortError(err)) return;
        setVulnGridScores(null);
        setVulnGridScoresError(
          err instanceof Error
            ? err.message
            : "Failed to load vulnerability grid scores",
        );
      })
      .finally(() => {
        if (!cancelled) setVulnGridScoresLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [needsVulnerabilityData, h3Resolution, scenario, vulnGridRetryToken]);

  // 4c. Lazy-load precomputed walking-network accessibility ONLY when an accessibility layer or Cell Drawer needs it
  useEffect(() => {
    if (h3Resolution !== 8) {
      setAccessibilityResponse(null);
      setAccessibilityError(null);
      setAccessibilityLoading(false);
      return;
    }
    if (!needsAccessibilityData) return;
    if (accessibilityResponse && accessibilityRetryToken === 0) return;
    let cancelled = false;
    const controller = new AbortController();
    const requestOptions =
      accessibilityRetryToken > 0
        ? { bypassCache: true, signal: controller.signal }
        : { signal: controller.signal };
    setAccessibilityLoading(true);
    setAccessibilityError(null);
    fetchUrbanAccessibilityGridScores(
      {
        location: "bengaluru",
        h3Resolution: 8,
        limit: 5000,
      },
      requestOptions,
    )
      .then((resp) => {
        if (!cancelled) {
          if (resp.supported) {
            setAccessibilityResponse(resp);
          } else {
            setAccessibilityResponse(null);
            setAccessibilityError("Street & amenity accessibility data unavailable.");
          }
        }
      })
      .catch((err: unknown) => {
        if (cancelled || controller.signal.aborted || isIntentionalAbortError(err)) return;
        setAccessibilityResponse(null);
        setAccessibilityError(
          err instanceof Error
            ? err.message
            : "Failed to load accessibility scores",
        );
      })
      .finally(() => {
        if (!cancelled) setAccessibilityLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [needsAccessibilityData, h3Resolution, accessibilityRetryToken, accessibilityResponse]);

  // 5b. Load verified Stage 6B GBA 369-ward & 5-corporation boundaries once on mount
  // (enables stackable ward/corporation overlays in H3 mode and point-in-polygon search resolution)
  useEffect(() => {
    if (wardBoundaries && wardBoundariesRetryToken === 0) return;
    let cancelled = false;
    const controller = new AbortController();
    setWardBoundariesLoading(true);
    setWardBoundariesError(null);
    fetchUrbanWardBoundaries({
      ...(wardBoundariesRetryToken > 0 ? { bypassCache: true } : {}),
      signal: controller.signal,
    })
      .then((resp) => {
        if (!cancelled) setWardBoundaries(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setWardBoundaries(null);
        setWardBoundariesError(
          err instanceof Error
            ? err.message
            : "Failed to load GBA 369-ward boundaries",
        );
      })
      .finally(() => {
        if (!cancelled) setWardBoundariesLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [wardBoundaries, wardBoundariesRetryToken]);

  // 5c. Load compact 369-ward choropleth scores for active CMIP6 scenario (cached; never refetched on corporation filter)
  useEffect(() => {
    if (geographyMode !== "wards") return;
    let cancelled = false;
    const controller = new AbortController();
    setWardGridScoresLoading(true);
    setWardGridScoresError(null);
    fetchUrbanWardGridScores(
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(wardGridRetryToken > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) setWardGridScores(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setWardGridScores(null);
        setWardGridScoresError(
          err instanceof Error
            ? err.message
            : "Failed to load GBA ward choropleth scores",
        );
      })
      .finally(() => {
        if (!cancelled) setWardGridScoresLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [geographyMode, scenario, wardGridRetryToken]);

  // 5d. Fetch full ward dossier detail ONLY when a specific ward is selected
  useEffect(() => {
    if (geographyMode !== "wards" || !selectedWardUid) {
      setWardDetail(null);
      setWardDetailError(null);
      setWardDetailLoading(false);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setWardDetailLoading(true);
    setWardDetailError(null);
    fetchUrbanWardDetail(
      selectedWardUid,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(wardDetailRetryToken > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) setWardDetail(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setWardDetail(null);
        setWardDetailError(
          err instanceof Error ? err.message : "Failed to load ward detail",
        );
      })
      .finally(() => {
        if (!cancelled) setWardDetailLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [geographyMode, selectedWardUid, scenario, wardDetailRetryToken]);

  // 5e. Fetch Adaptation Priority Index scores for all 369 wards when in GBA Wards mode
  useEffect(() => {
    if (geographyMode !== "wards") return;
    let cancelled = false;
    const controller = new AbortController();
    setWardAdaptationPriorityLoading(true);
    setWardAdaptationPriorityError(null);
    fetchAdaptationPriorityWards(
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(wardGridRetryToken > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) setWardAdaptationPriority(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setWardAdaptationPriority(null);
        setWardAdaptationPriorityError(
          err instanceof Error
            ? err.message
            : "Failed to load Adaptation Priority Index scores",
        );
      })
      .finally(() => {
        if (!cancelled) setWardAdaptationPriorityLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [geographyMode, scenario, wardGridRetryToken]);

  // 5f. Fetch selected ward Adaptation Priority detail & sensitivity analysis
  useEffect(() => {
    if (geographyMode !== "wards" || !selectedWardUid) {
      setWardPriorityDetail(null);
      setWardPriorityDetailLoading(false);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setWardPriorityDetailLoading(true);
    fetchAdaptationPriorityWardDetail(
      selectedWardUid,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(wardDetailRetryToken > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) setWardPriorityDetail(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setWardPriorityDetail(null);
      })
      .finally(() => {
        if (!cancelled) setWardPriorityDetailLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [geographyMode, selectedWardUid, scenario, wardDetailRetryToken]);

  // 5g. Fetch selected ward Intervention Intelligence (Stage 8)
  useEffect(() => {
    if (geographyMode !== "wards" || !selectedWardUid) {
      setWardInterventions(null);
      setWardInterventionsLoading(false);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setWardInterventionsLoading(true);
    fetchWardInterventions(
      selectedWardUid,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(wardDetailRetryToken > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) setWardInterventions(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setWardInterventions(null);
      })
      .finally(() => {
        if (!cancelled) setWardInterventionsLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [geographyMode, selectedWardUid, scenario, wardDetailRetryToken]);

  // 5. Load live weather & air quality for selected H3 cell
  useEffect(() => {
    if (!selectedCellId) {
      setLiveEnv(null);
      setLiveEnvError(null);
      return;
    }
    let cancelled = false;
    setLiveEnvLoading(true);
    setLiveEnvError(null);
    fetchCurrentEnvironment({ h3Index: selectedCellId })
      .then((resp) => {
        if (!cancelled) setLiveEnv(resp);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLiveEnv(null);
          setLiveEnvError(
            err instanceof Error ? err.message : "Live weather/AQ unavailable",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLiveEnvLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedCellId]);

  const handleSelectNeighbourhood = useCallback(
    (
      name: string,
      lat: number,
      lon: number,
      meta?: {
        resultType?: BengaluruSearchResultType;
        wardUid?: string | null;
        zoom?: number;
        subtitle?: string;
      },
    ) => {
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
      setSelectedNeighbourhood(name);
      setSearchTarget({
        name,
        lat,
        lon,
        zoom: meta?.zoom ?? 13.8,
        requestId: Date.now(),
      });

      const resolvedWardUid =
        meta?.wardUid ??
        findContainingWardUid(lat, lon, wardBoundaries?.wards_geojson);

      // Find nearest canonical H3 r8 cell
      const searchPool: Array<{
        h3_cell_id: string;
        centroid_latitude: number;
        centroid_longitude: number;
      }> =
        urbanGridCells.length > 0
          ? urbanGridCells
          : (vulnResponse?.cells ?? []);
      let nearestCellId: string | null = null;
      if (searchPool.length > 0) {
        let nearest = searchPool[0];
        let bestSq = Number.POSITIVE_INFINITY;
        for (const c of searchPool) {
          const sq =
            (c.centroid_latitude - lat) ** 2 + (c.centroid_longitude - lon) ** 2;
          if (sq < bestSq) {
            bestSq = sq;
            nearest = c;
          }
        }
        nearestCellId = nearest.h3_cell_id;
      }

      // If user explicitly picked a GBA Ward or is in Ward mode and point lies in a ward
      if (meta?.resultType === "ward" && resolvedWardUid) {
        setGeographyMode("wards");
        setCorporationFilter(null);
        setSelectedCellId(null);
        setSelectedWardUid(resolvedWardUid);
        setSearchMatchNote(`${name} · Exact GBA ward boundary`);
      } else if (geographyMode === "wards" && resolvedWardUid) {
        setCorporationFilter(null);
        setSelectedWardUid(resolvedWardUid);
        setSearchMatchNote(`${name} · Resolved to containing GBA ward`);
      } else if (geographyMode === "wards" && !resolvedWardUid) {
        // Locality lies outside 369 GBA municipal limits -> switch honestly to nearest H3 cell
        setGeographyMode("h3");
        setSelectedWardUid(null);
        if (nearestCellId) setSelectedCellId(nearestCellId);
        setSearchMatchNote(
          `${name} · Outside GBA ward limits; showing nearest H3 r8 cell`,
        );
      } else {
        if (nearestCellId) setSelectedCellId(nearestCellId);
        setSearchMatchNote(
          resolvedWardUid
            ? `${name} · Nearest H3 r8 cell (within GBA)`
            : `${name} · Nearest H3 r8 cell (outside GBA limits)`,
        );
      }
    },
    [geographyMode, urbanGridCells, vulnResponse, wardBoundaries],
  );

  // Sync geography=h3 | geography=wards and active metro admin overlays (?admin=...) into URL query params
  useEffect(() => {
    if (typeof window === "undefined") return;
    const current = new URLSearchParams(window.location.search);
    let changed = false;
    if (current.get("geography") !== geographyMode) {
      current.set("geography", geographyMode);
      changed = true;
    }
    const activeAdminLevels = (
      Object.entries(METRO_ADMIN_OVERLAY_TO_LEVEL) as Array<
        [MetroAdminOverlayKey, MetroAdminLevelKey]
      >
    )
      .filter(([overlayKey]) => contextOverlays[overlayKey])
      .map(([, level]) => level)
      .sort();
    const nextAdminParam = activeAdminLevels.join(",");
    const prevAdminParam = current.get("admin") ?? "";
    if (nextAdminParam !== prevAdminParam) {
      if (nextAdminParam) {
        current.set("admin", nextAdminParam);
      } else {
        current.delete("admin");
      }
      changed = true;
    }
    if (changed) {
      const nextSearch = current.toString();
      const nextUrl = `${window.location.pathname}${nextSearch ? `?${nextSearch}` : ""}${window.location.hash}`;
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, [
    geographyMode,
    contextOverlays.municipalityBoundaries,
    contextOverlays.gramPanchayatBoundaries,
    contextOverlays.villageBoundaries,
    contextOverlays.talukBoundaries,
  ]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handlePopState = () => {
      const params = new URLSearchParams(window.location.search);
      const g = params.get("geography");
      if (g === "wards" || g === "h3") {
        setGeographyMode((prev) => (prev === g ? prev : g));
      }
      const adminParam = params.get("admin") ?? "";
      const requested = new Set(
        adminParam
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      );
      setContextOverlays((prev) => ({
        ...prev,
        municipalityBoundaries: requested.has("municipality"),
        gramPanchayatBoundaries: requested.has("gram_panchayat"),
        villageBoundaries: requested.has("village"),
        talukBoundaries: requested.has("taluk"),
      }));
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  // Lazy-load Stage 12.6 Air Quality overview (stations + native ~40 km CAMS grid) only when toggled on
  useEffect(() => {
    if (
      !contextOverlays.airQualityStations &&
      !contextOverlays.airQualityModelGrid
    ) {
      return;
    }
    if (airQualityOverview) return;
    let cancelled = false;
    const controller = new AbortController();
    getAirQualityOverview({ signal: controller.signal })
      .then((resp) => {
        if (!cancelled) setAirQualityOverview(resp);
      })
      .catch(() => {
        // Non-blocking: overlays stay empty if AQ endpoint is unreachable
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    contextOverlays.airQualityStations,
    contextOverlays.airQualityModelGrid,
    airQualityOverview,
  ]);

  // Lazy-load enabled metropolitan administrative boundary overlays on demand (never fetches disabled levels)
  useEffect(() => {
    const enabledLevels = (
      Object.entries(METRO_ADMIN_OVERLAY_TO_LEVEL) as Array<
        [MetroAdminOverlayKey, MetroAdminLevelKey]
      >
    )
      .filter(([overlayKey]) => contextOverlays[overlayKey])
      .map(([, level]) => level);

    if (enabledLevels.length === 0) return;

    let cancelled = false;
    const controller = new AbortController();

    enabledLevels.forEach((level) => {
      if (metroAdminBoundaries[level]) return;
      setMetroAdminStatus((prev) => ({
        ...prev,
        [level]: { ...prev[level], loading: true, error: null },
      }));
      getAdminBoundaries(level, { signal: controller.signal })
        .then((resp) => {
          if (cancelled) return;
          setMetroAdminBoundaries((prev) => ({ ...prev, [level]: resp }));
          setMetroAdminStatus((prev) => ({
            ...prev,
            [level]: {
              loading: false,
              available: resp.available,
              featureCount: resp.feature_count,
              unavailableReason: resp.unavailable_reason,
              error: null,
            },
          }));
        })
        .catch((err: unknown) => {
          if (cancelled || isIntentionalAbortError(err)) return;
          setMetroAdminStatus((prev) => ({
            ...prev,
            [level]: {
              loading: false,
              available: false,
              featureCount: 0,
              unavailableReason: null,
              error:
                err instanceof Error
                  ? err.message
                  : "Failed to load administrative boundaries",
            },
          }));
        });
    });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    contextOverlays.municipalityBoundaries,
    contextOverlays.gramPanchayatBoundaries,
    contextOverlays.villageBoundaries,
    contextOverlays.talukBoundaries,
    metroAdminBoundaries,
  ]);

  const handleSelectLayer = useCallback(
    (layer: UrbanH3LayerKey) => {
      // Stage 12.3: Changing the analytical layer NEVER silently changes geography mode
      const resolved = selectPrimaryAnalyticalLayer(layer, geographyMode);
      setActiveLayer(resolved.activeLayer);
      if (
        (resolved.activeLayer === "predicted_lst_anomaly" ||
          resolved.activeLayer === "park_accessibility" ||
          resolved.activeLayer === "healthcare_accessibility" ||
          resolved.activeLayer === "street_connectivity") &&
        h3Resolution !== 8
      ) {
        setH3Resolution(8);
      }
    },
    [geographyMode, h3Resolution],
  );

  const handleToggleContextOverlay = useCallback((key: ContextOverlayKey) => {
    setContextOverlays((prev) => ({
      ...prev,
      [key]: !prev[key],
    }));
  }, []);

  const handleBasemapModeChange = useCallback((nextMode: BasemapMode) => {
    setBasemapMode(nextMode);
    if (nextMode === "3d") {
      setContextOverlays((prev) => ({ ...prev, buildings3d: true }));
    }
  }, []);

  const selectedVulnCell = useMemo(
    () =>
      vulnResponse?.cells.find((c) => c.h3_cell_id === selectedCellId) ?? null,
    [selectedCellId, vulnResponse],
  );

  const selectedVulnGridCell = useMemo(() => {
    if (!selectedCellId || !vulnGridScores) return null;
    return indexVulnerabilityGridScoresByH3(vulnGridScores).get(selectedCellId) ?? null;
  }, [selectedCellId, vulnGridScores]);

  const selectedAccessibilityCell = useMemo(() => {
    if (!selectedCellId || !accessibilityResponse) return null;
    return indexAccessibilityGridScoresByH3(accessibilityResponse).get(selectedCellId) ?? null;
  }, [selectedCellId, accessibilityResponse]);

  const selectedLstCell = useMemo(() => {
    if (!selectedCellId || !lstResponse) return null;
    return indexLstPredictionsByH3(lstResponse).get(selectedCellId) ?? null;
  }, [selectedCellId, lstResponse]);

  const selectedClimateCell = useMemo(
    () =>
      climateResponse?.cell_features.find(
        (c) => c.h3_cell_id === selectedCellId,
      ) ?? null,
    [climateResponse, selectedCellId],
  );

  const handleGeographyModeChange = useCallback(
    (nextMode: "h3" | "wards") => {
      // Stage 12.3: Preserve the selected analytical layer; if incompatible (e.g. API in Metropolitan View),
      // MapLayerDock surfaces an explicit user-initiated action instead of silently switching metrics.
      setGeographyMode(nextMode);
      if (nextMode === "wards") {
        setSelectedCellId(null);
      } else {
        setSelectedWardUid(null);
      }
    },
    [],
  );

  const handleCorporationFilterChange = useCallback(
    (corp: GbaCorporationName | null) => {
      setCorporationFilter(corp);
      if (corp && selectedWardUid && wardGridScores) {
        const selectedRec = indexWardGridScoresByUid(wardGridScores).get(
          selectedWardUid,
        );
        if (
          selectedRec &&
          selectedRec.corporation.toLowerCase() !== corp.toLowerCase()
        ) {
          setSelectedWardUid(null);
        }
      }
    },
    [selectedWardUid, wardGridScores],
  );

  const selectedWardSummary = useMemo(() => {
    if (!selectedWardUid || !wardGridScores) return null;
    return indexWardGridScoresByUid(wardGridScores).get(selectedWardUid) ?? null;
  }, [selectedWardUid, wardGridScores]);

  const isViirsLayerActive =
    activeLayer === "viirs_day_lst" ||
    activeLayer === "viirs_night_lst" ||
    activeLayer === "viirs_day_night_diff";

  // Stage 13: Lazily fetch NASA VIIRS VNP21A2.002 H3 or Ward scores ONLY when a VIIRS layer is selected
  useEffect(() => {
    if (!isViirsLayerActive) return;
    let cancelled = false;
    const controller = new AbortController();
    setViirsLoading(true);
    const params = { season: viirsSeason, year: viirsYear };

    const req =
      geographyMode === "wards"
        ? getHistoricalHeatWardScores(params, { signal: controller.signal }).then(
            (resp) => {
              if (!cancelled) setViirsWardScores(resp);
            },
          )
        : getHistoricalHeatGridScores(params, { signal: controller.signal }).then(
            (resp) => {
              if (!cancelled) setViirsGridScores(resp);
            },
          );

    req
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
      })
      .finally(() => {
        if (!cancelled) setViirsLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [isViirsLayerActive, geographyMode, viirsSeason, viirsYear]);

  const wardViewStats = useMemo(() => {
    if (geographyMode !== "wards" || !wardBoundaries?.wards_geojson) return null;
    if (isViirsLayerActive) {
      const wards = (viirsWardScores?.wards ?? []).filter(
        (w) => !corporationFilter || w.corporation.toLowerCase() === corporationFilter.toLowerCase(),
      );
      return {
        renderedWards: wards.length,
        partialWards: wards.filter((w) => w.is_small_ward_sub_viirs_1km).length,
      };
    }
    const built =
      activeLayer === "adaptation_priority"
        ? buildAdaptationPriorityGeoJson(
            wardBoundaries.wards_geojson,
            wardAdaptationPriority,
            selectedWardUid,
            corporationFilter,
          )
        : buildWardChoroplethGeoJson(
            wardBoundaries.wards_geojson,
            wardGridScores,
            activeLayer,
            selectedWardUid,
            corporationFilter,
          );
    return {
      renderedWards: built.renderedWards,
      partialWards: built.partialWards,
    };
  }, [
    geographyMode,
    wardBoundaries,
    wardGridScores,
    wardAdaptationPriority,
    isViirsLayerActive,
    viirsWardScores,
    activeLayer,
    selectedWardUid,
    corporationFilter,
  ]);

  const activeLayerErrorState = useMemo<{
    message: string;
    onRetry: () => void;
  } | null>(() => {
    if (geographyMode === "wards") {
      if (wardBoundariesError) {
        return {
          message: wardBoundariesError,
          onRetry: () => setWardBoundariesRetryToken((n) => n + 1),
        };
      }
      if (wardGridScoresError) {
        return {
          message: wardGridScoresError,
          onRetry: () => setWardGridRetryToken((n) => n + 1),
        };
      }
      return null;
    }
    if (activeLayer === "predicted_lst_anomaly") {
      return lstError
        ? {
            message: lstError,
            onRetry: () => setLstRetryToken((n) => n + 1),
          }
        : null;
    }
    if (activeLayer === "heat_hazard") {
      return climateError
        ? {
            message: climateError,
            onRetry: () => setClimateRetryToken((n) => n + 1),
          }
        : null;
    }
    if (
      activeLayer === "network_accessibility" ||
      activeLayer === "park_accessibility" ||
      activeLayer === "healthcare_accessibility" ||
      activeLayer === "street_connectivity"
    ) {
      return accessibilityError
        ? {
            message: accessibilityError,
            onRetry: () => setAccessibilityRetryToken((n) => n + 1),
          }
        : null;
    }
    if (h3Resolution === 8 && vulnGridScoresError) {
      return {
        message: vulnGridScoresError,
        onRetry: () => setVulnGridRetryToken((n) => n + 1),
      };
    }
    return null;
  }, [
    geographyMode,
    wardBoundariesError,
    wardGridScoresError,
    activeLayer,
    h3Resolution,
    lstError,
    climateError,
    accessibilityError,
    vulnGridScoresError,
  ]);

  return (
    <main className="relative h-[calc(100vh-3.5rem)] w-full overflow-hidden bg-[#090E16]">
      <MapboxView
        cities={[BENGALURU_CITY]}
        selectedCityName={BENGALURU_CITY.name}
        focusedCityName={BENGALURU_CITY.name}
        focusRequestId={0}
        searchTarget={searchTarget}
        areaRisk={null}
        regionalMapping={null}
        regionBoundary={null}
        localUrbanCell={null}
        climateOverlayEnabled={false}
        climateOverlays={[]}
        urbanH3Enabled={true}
        urbanH3Cells={vulnResponse?.cells ?? []}
        urbanGridCells={h3Resolution === 8 ? urbanGridCells : []}
        urbanWeatherCells={[]}
        urbanLstPredictions={lstResponse?.predictions ?? []}
        urbanLstResponse={lstResponse}
        urbanClimateResponse={climateResponse}
        urbanVulnGridScores={vulnGridScores}
        urbanAccessibilityResponse={accessibilityResponse}
        urbanH3Layer={activeLayer}
        urbanH3Opacity={opacity}
        selectedUrbanH3CellId={selectedCellId}
        onSelectUrbanH3Cell={(cellId) => {
          setSelectedAdminUnit(null);
          setSelectedCellId(cellId);
        }}
        geographyMode={geographyMode}
        wardBoundaries={wardBoundaries}
        wardGridScores={wardGridScores}
        wardAdaptationPriority={wardAdaptationPriority}
        corporationFilter={corporationFilter}
        selectedWardUid={selectedWardUid}
        onSelectWard={(wardUid) => {
          setSelectedAdminUnit(null);
          setSelectedWardUid(wardUid);
        }}
        basemapMode={basemapMode}
        contextOverlays={contextOverlays}
        metroAdminBoundaries={metroAdminBoundaries}
        airQualityOverview={airQualityOverview}
        viirsGridScores={viirsGridScores}
        viirsWardScores={viirsWardScores}
        selectedAdminUnitId={selectedAdminUnit?.admin_id ?? null}
        onSelectAdminUnit={(unit) => {
          setSelectedCellId(null);
          setSelectedAdminUnit(unit);
        }}
        onSelectCity={() => {}}
        onInspectArea={() => {}}
      />

      <MapSearchScenarioBar
        selectedNeighbourhood={selectedNeighbourhood}
        onSelectNeighbourhood={handleSelectNeighbourhood}
        scenario={scenario}
        onScenarioChange={setScenario}
        isStaticLstLayerActive={
          activeLayer === "predicted_lst_anomaly" || isViirsLayerActive
        }
        searchMatchNote={searchMatchNote}
      />

      <BasemapSwitcher
        mode={basemapMode}
        onChange={handleBasemapModeChange}
        offsetRight={Boolean(
          (geographyMode === "wards" && selectedWardUid) ||
            selectedCellId ||
            selectedAdminUnit,
        )}
      />

      <MapLayerDock
        activeLayer={activeLayer}
        onSelectLayer={handleSelectLayer}
        opacity={opacity}
        onOpacityChange={setOpacity}
        h3Resolution={h3Resolution}
        onResolutionChange={setH3Resolution}
        loading={
          geographyMode === "wards"
            ? wardBoundariesLoading ||
              wardGridScoresLoading ||
              wardAdaptationPriorityLoading ||
              viirsLoading
            : vulnLoading ||
              lstLoading ||
              climateLoading ||
              vulnGridScoresLoading ||
              accessibilityLoading ||
              viirsLoading
        }
        lstResponse={lstResponse}
        lstModels={lstModels}
        lstError={lstError}
        activeLayerError={activeLayerErrorState?.message ?? null}
        onRetryActiveLayer={activeLayerErrorState?.onRetry ?? null}
        geographyMode={geographyMode}
        onGeographyModeChange={handleGeographyModeChange}
        corporationFilter={corporationFilter}
        onCorporationFilterChange={handleCorporationFilterChange}
        wardCountInView={wardViewStats?.renderedWards ?? null}
        partialWardCountInView={wardViewStats?.partialWards ?? null}
        basemapMode={basemapMode}
        contextOverlays={contextOverlays}
        onToggleContextOverlay={handleToggleContextOverlay}
        metroAdminStatus={metroAdminStatus}
        viirsSeason={viirsSeason}
        onViirsSeasonChange={setViirsSeason}
        viirsYear={viirsYear}
        onViirsYearChange={setViirsYear}
      />

      {selectedAdminUnit &&
      !(geographyMode === "wards" && selectedWardUid) &&
      !selectedCellId ? (
        <AdminReferenceCard
          unit={selectedAdminUnit}
          scenario={scenario}
          onClose={() => setSelectedAdminUnit(null)}
        />
      ) : null}

      {geographyMode === "wards" && selectedWardUid ? (
        <WardContextDrawer
          wardUid={selectedWardUid}
          scenario={scenario}
          summaryItem={selectedWardSummary}
          detail={wardDetail}
          priorityDetail={wardPriorityDetail}
          priorityLoading={wardPriorityDetailLoading}
          interventionsData={wardInterventions}
          interventionsLoading={wardInterventionsLoading}
          loading={wardDetailLoading}
          error={wardDetailError ?? wardAdaptationPriorityError}
          onRetry={() => setWardDetailRetryToken((n) => n + 1)}
          onClose={() => setSelectedWardUid(null)}
        />
      ) : selectedCellId ? (
        <CellContextDrawer
          cellId={selectedCellId}
          scenario={scenario}
          vulnCell={selectedVulnCell}
          vulnGridCell={selectedVulnGridCell}
          accessibilityCell={selectedAccessibilityCell}
          accessibilityResponse={accessibilityResponse}
          lstCell={selectedLstCell}
          lstResponse={lstResponse}
          lstError={lstError}
          liveEnv={liveEnv}
          liveEnvLoading={liveEnvLoading}
          liveEnvError={liveEnvError}
          climateResponse={climateResponse}
          climateCell={selectedClimateCell}
          onClose={() => setSelectedCellId(null)}
        />
      ) : null}
    </main>
  );
}
