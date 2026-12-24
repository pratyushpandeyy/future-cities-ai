"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import MapboxView from "@/components/MapboxView";
import MapSearchScenarioBar from "@/components/explore/MapSearchScenarioBar";
import MapLayerDock from "@/components/explore/MapLayerDock";
import CellContextDrawer from "@/components/explore/CellContextDrawer";
import WardContextDrawer from "@/components/explore/WardContextDrawer";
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
  indexAccessibilityGridScoresByH3,
  indexLstPredictionsByH3,
  indexVulnerabilityGridScoresByH3,
  indexWardGridScoresByUid,
  type AdaptationPriorityWardsResponse,
  type GbaCorporationName,
  type LiveEnvironmentCurrentResponse,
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
  const { scenario, setScenario } = useScenario();

  const [selectedNeighbourhood, setSelectedNeighbourhood] =
    useState("Bengaluru Central");
  const [focusRequestId, setFocusRequestId] = useState(0);
  const [h3Resolution, setH3Resolution] = useState<number>(8);
  const [activeLayer, setActiveLayer] = useState<UrbanH3LayerKey>(
    "predicted_lst_anomaly",
  );
  const [opacity, setOpacity] = useState<number>(0.76);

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
  const [geographyMode, setGeographyMode] = useState<"h3" | "wards">("h3");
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

  // 4. Load CMIP6 deployment projections for active SSP / GCM / Period / Month
  // Request all 4,752 H3 r8 cells (limit=5000) so CMIP6 Macro Heat Hazard covers
  // the complete canonical Bengaluru grid without duplicating polygon geometry.
  useEffect(() => {
    let cancelled = false;
    const climateLimit = h3Resolution === 8 ? 5000 : h3Resolution <= 6 ? 160 : 1500;
    const requestOptions =
      climateRetryToken > 0 ? { bypassCache: true } : undefined;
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
        if (!cancelled) {
          setClimateResponse(null);
          setClimateError(
            err instanceof Error
              ? err.message
              : "Failed to load CMIP6 climate projections",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setClimateLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [h3Resolution, scenario, climateRetryToken]);

  // 4b. Load compact full-grid vulnerability scores (all 4,752 H3 r8 cells, no polygons/OSMnx)
  // Static land-cover & population inputs are cached independently on the backend.
  useEffect(() => {
    let cancelled = false;
    if (h3Resolution !== 8) {
      setVulnGridScores(null);
      setVulnGridScoresError(null);
      setVulnGridScoresLoading(false);
      return;
    }
    const requestOptions =
      vulnGridRetryToken > 0
        ? { bypassCache: true, timeoutMs: 45_000 }
        : { timeoutMs: 45_000 };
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
        if (!cancelled) {
          setVulnGridScores(null);
          setVulnGridScoresError(
            err instanceof Error
              ? err.message
              : "Failed to load vulnerability grid scores",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setVulnGridScoresLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [h3Resolution, scenario, vulnGridRetryToken]);

  // 4c. Load precomputed walking-network accessibility scores (static 2026 OSM snapshot)
  // Decoupled from CMIP6 scenario changes so it never refetches when SSP/period/month changes.
  useEffect(() => {
    let cancelled = false;
    if (h3Resolution !== 8) {
      setAccessibilityResponse(null);
      setAccessibilityError(null);
      setAccessibilityLoading(false);
      return;
    }
    const requestOptions =
      accessibilityRetryToken > 0 ? { bypassCache: true } : undefined;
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
        if (!cancelled) {
          setAccessibilityResponse(null);
          setAccessibilityError(
            err instanceof Error
              ? err.message
              : "Failed to load accessibility scores",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setAccessibilityLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [h3Resolution, accessibilityRetryToken]);

  // 5b. Load verified Stage 6B GBA 369-ward & 5-corporation boundaries once when entering ward mode
  useEffect(() => {
    if (geographyMode !== "wards") return;
    let cancelled = false;
    const requestOptions =
      wardBoundariesRetryToken > 0 ? { bypassCache: true } : undefined;
    setWardBoundariesLoading(true);
    setWardBoundariesError(null);
    fetchUrbanWardBoundaries(requestOptions)
      .then((resp) => {
        if (!cancelled) setWardBoundaries(resp);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setWardBoundaries(null);
          setWardBoundariesError(
            err instanceof Error
              ? err.message
              : "Failed to load GBA 369-ward boundaries",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setWardBoundariesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [geographyMode, wardBoundariesRetryToken]);

  // 5c. Load compact 369-ward choropleth scores for active CMIP6 scenario (cached; never refetched on corporation filter)
  useEffect(() => {
    if (geographyMode !== "wards") return;
    let cancelled = false;
    const requestOptions =
      wardGridRetryToken > 0 ? { bypassCache: true } : undefined;
    setWardGridScoresLoading(true);
    setWardGridScoresError(null);
    fetchUrbanWardGridScores(
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      requestOptions,
    )
      .then((resp) => {
        if (!cancelled) setWardGridScores(resp);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setWardGridScores(null);
          setWardGridScoresError(
            err instanceof Error
              ? err.message
              : "Failed to load GBA ward choropleth scores",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setWardGridScoresLoading(false);
      });
    return () => {
      cancelled = true;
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
    const requestOptions =
      wardDetailRetryToken > 0 ? { bypassCache: true } : undefined;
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
      requestOptions,
    )
      .then((resp) => {
        if (!cancelled) setWardDetail(resp);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setWardDetail(null);
          setWardDetailError(
            err instanceof Error ? err.message : "Failed to load ward detail",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setWardDetailLoading(false);
      });
    return () => {
      cancelled = true;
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
    setWardInterventionsLoading(true);
    fetchWardInterventions(selectedWardUid, {
      year: scenario.year,
      scenario: scenario.ssp,
      model: resolveClimateModelParam(scenario.model),
      month: scenario.month,
    })
      .then((resp) => {
        if (!cancelled) setWardInterventions(resp);
      })
      .catch(() => {
        if (!cancelled) setWardInterventions(null);
      })
      .finally(() => {
        if (!cancelled) setWardInterventionsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [geographyMode, selectedWardUid, scenario, wardDetailRetryToken]);

  // 5e. Fetch Adaptation Priority Index scores for all 369 wards when in GBA Wards mode
  useEffect(() => {
    if (geographyMode !== "wards") return;
    let cancelled = false;
    setWardAdaptationPriorityLoading(true);
    setWardAdaptationPriorityError(null);
    fetchAdaptationPriorityWards({
      year: scenario.year,
      scenario: scenario.ssp,
      model: resolveClimateModelParam(scenario.model),
      month: scenario.month,
    })
      .then((resp) => {
        if (!cancelled) setWardAdaptationPriority(resp);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setWardAdaptationPriority(null);
          setWardAdaptationPriorityError(
            err instanceof Error
              ? err.message
              : "Failed to load Adaptation Priority Index scores",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setWardAdaptationPriorityLoading(false);
      });
    return () => {
      cancelled = true;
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
    setWardPriorityDetailLoading(true);
    fetchAdaptationPriorityWardDetail(selectedWardUid, {
      year: scenario.year,
      scenario: scenario.ssp,
      model: resolveClimateModelParam(scenario.model),
      month: scenario.month,
    })
      .then((resp) => {
        if (!cancelled) setWardPriorityDetail(resp);
      })
      .catch(() => {
        if (!cancelled) setWardPriorityDetail(null);
      })
      .finally(() => {
        if (!cancelled) setWardPriorityDetailLoading(false);
      });
    return () => {
      cancelled = true;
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
    setWardInterventionsLoading(true);
    fetchWardInterventions(selectedWardUid, {
      year: scenario.year,
      scenario: scenario.ssp,
      model: resolveClimateModelParam(scenario.model),
      month: scenario.month,
    })
      .then((resp) => {
        if (!cancelled) setWardInterventions(resp);
      })
      .catch(() => {
        if (!cancelled) setWardInterventions(null);
      })
      .finally(() => {
        if (!cancelled) setWardInterventionsLoading(false);
      });
    return () => {
      cancelled = true;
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
    (name: string, lat: number, lon: number) => {
      setSelectedNeighbourhood(name);
      setFocusRequestId((n) => n + 1);
      const searchPool: Array<{
        h3_cell_id: string;
        centroid_latitude: number;
        centroid_longitude: number;
      }> =
        urbanGridCells.length > 0
          ? urbanGridCells
          : (vulnResponse?.cells ?? []);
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
        setSelectedCellId(nearest.h3_cell_id);
      }
    },
    [activeLayer, urbanGridCells, vulnResponse],
  );

  const handleSelectLayer = useCallback(
    (layer: UrbanH3LayerKey) => {
      setActiveLayer(layer);
      if (layer === "predicted_lst_anomaly" && h3Resolution !== 8) {
        setH3Resolution(8);
      }
    },
    [h3Resolution],
  );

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
      setGeographyMode(nextMode);
      if (nextMode === "wards") {
        setSelectedCellId(null);
      } else {
        setSelectedWardUid(null);
        if (activeLayer === "adaptation_priority") {
          setActiveLayer("predicted_lst_anomaly");
        }
      }
    },
    [activeLayer],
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

  const wardViewStats = useMemo(() => {
    if (geographyMode !== "wards" || !wardBoundaries?.wards_geojson) return null;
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
    if (activeLayer === "network_accessibility") {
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
        focusRequestId={focusRequestId}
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
        onSelectUrbanH3Cell={setSelectedCellId}
        geographyMode={geographyMode}
        wardBoundaries={wardBoundaries}
        wardGridScores={wardGridScores}
        wardAdaptationPriority={wardAdaptationPriority}
        corporationFilter={corporationFilter}
        selectedWardUid={selectedWardUid}
        onSelectWard={setSelectedWardUid}
        onSelectCity={() => {}}
        onInspectArea={() => {}}
      />

      <MapSearchScenarioBar
        selectedNeighbourhood={selectedNeighbourhood}
        onSelectNeighbourhood={handleSelectNeighbourhood}
        scenario={scenario}
        onScenarioChange={setScenario}
        isStaticLstLayerActive={activeLayer === "predicted_lst_anomaly"}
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
              wardAdaptationPriorityLoading
            : vulnLoading ||
              lstLoading ||
              climateLoading ||
              vulnGridScoresLoading ||
              accessibilityLoading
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
      />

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
