"use client";

import Link from "next/link";
import { memo, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Info,
  MapPin,
} from "lucide-react";
import { useScenario } from "@/lib/scenario/ScenarioContext";
import { resolveClimateModelParam } from "@/lib/scenario/scenarioConfig";
import {
  fetchThreeWardDemonstration,
  fetchUrbanWardBoundaries,
  isIntentionalAbortError,
  type DemoWardRecord,
  type EvidenceMatrixRow,
  type ThreeWardDemonstrationResponse,
  type UrbanWardBoundariesResponse,
} from "@/lib/api";

const WARD_ACCENTS: Record<
  string,
  { fill: string; border: string; text: string; bar: string; badge: string }
> = {
  central_033: {
    fill: "#0284c7",
    border: "border-sky-500/40",
    text: "text-sky-300",
    bar: "bg-sky-500/85",
    badge: "border-sky-500/40 bg-sky-950/40 text-sky-200",
  },
  west_050: {
    fill: "#10b981",
    border: "border-emerald-500/40",
    text: "text-emerald-300",
    bar: "bg-emerald-500/85",
    badge: "border-emerald-500/40 bg-emerald-950/40 text-emerald-200",
  },
  east_010: {
    fill: "#f59e0b",
    border: "border-amber-500/40",
    text: "text-amber-300",
    bar: "bg-amber-500/85",
    badge: "border-amber-500/40 bg-amber-950/40 text-amber-200",
  },
};

type MapMetricKey = "viirs_day" | "viirs_night" | "tree_cover" | "built_up";

const MAP_METRIC_LABELS: Record<MapMetricKey, { label: string; unit: string }> = {
  viirs_day: { label: "VIIRS Daytime LST", unit: "°C" },
  viirs_night: { label: "VIIRS Nighttime LST", unit: "°C" },
  tree_cover: { label: "Tree Cover (2021)", unit: "%" },
  built_up: { label: "Built-Up Land Cover", unit: "%" },
};

type Position = [number, number];
type Ring = Position[];
type PolygonCoords = Ring[];

interface ProjectedWardPath {
  uid: string;
  d: string;
}

interface ProjectedBoundarySet {
  viewW: number;
  viewH: number;
  backgroundPaths: ProjectedWardPath[];
  demoPaths: ProjectedWardPath[];
}

function extractPolygons(geometry: { type: string; coordinates: unknown }): PolygonCoords[] {
  if (geometry.type === "Polygon") return [geometry.coordinates as PolygonCoords];
  if (geometry.type === "MultiPolygon") return geometry.coordinates as PolygonCoords[];
  return [];
}

function fmtNum(v: number | null | undefined, digits = 1, suffix = ""): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "Unavailable";
  return `${v.toFixed(digits)}${suffix}`;
}

function barWidth(v: number | null | undefined, max: number): number {
  if (v === null || v === undefined || !Number.isFinite(v) || max <= 0) return 0;
  return Math.max(2, Math.min(100, (v / max) * 100));
}

function getMapMetricDisplay(w: DemoWardRecord, mapMetric: MapMetricKey): string {
  if (mapMetric === "viirs_day") return fmtNum(w.viirs_day_lst_c, 2, " °C");
  if (mapMetric === "viirs_night") return fmtNum(w.viirs_night_lst_c, 2, " °C");
  if (mapMetric === "tree_cover") return fmtNum(w.tree_cover_pct, 1, "%");
  return fmtNum(w.built_up_pct, 1, "%");
}

const URBAN_FORM_METRICS: Array<{
  label: string;
  unit: string;
  max: number;
  source: string;
  get: (w: DemoWardRecord) => number | null;
  fmt: (v: number | null) => string;
}> = [
  {
    label: "OSM Building Footprint Coverage",
    unit: "%",
    max: 50,
    source: "OSM 2024–2025 (distinct from built-up land cover)",
    get: (w) => w.building_footprint_pct,
    fmt: (v) => fmtNum(v, 1, "%"),
  },
  {
    label: "ESA WorldCover Built-Up Land Cover",
    unit: "%",
    max: 100,
    source: "ESA WorldCover v200 (2021, 10 m)",
    get: (w) => w.built_up_pct,
    fmt: (v) => fmtNum(v, 1, "%"),
  },
  {
    label: "Tree Cover",
    unit: "%",
    max: 65,
    source: "ESA WorldCover v200 (2021, 10 m)",
    get: (w) => w.tree_cover_pct,
    fmt: (v) => fmtNum(v, 1, "%"),
  },
  {
    label: "Surface Water Cover",
    unit: "%",
    max: 10,
    source: "ESA WorldCover v200 (2021, 10 m)",
    get: (w) => w.water_cover_pct,
    fmt: (v) => fmtNum(v, 2, "%"),
  },
  {
    label: "Road-Length Density",
    unit: "km/km²",
    max: 40,
    source: "OSM Road Network 2024–2025",
    get: (w) => w.road_length_density_km_per_km2,
    fmt: (v) => fmtNum(v, 1, " km/km²"),
  },
  {
    label: "Elevation",
    unit: "m",
    max: 960,
    source: "Copernicus DEM GLO-30",
    get: (w) => w.elevation_m,
    fmt: (v) => fmtNum(v, 0, " m"),
  },
  {
    label: "Population Density (WorldPop 2020)",
    unit: "people/km²",
    max: 65000,
    source: "WorldPop 2020 baseline (linear area-weighted)",
    get: (w) => w.population_density_per_km2,
    fmt: (v) => (v !== null ? `${Math.round(v).toLocaleString()} /km²` : "Unavailable"),
  },
];

/**
 * Memoized static layer for the 366 non-demonstration GBA ward polygons.
 * Preserves full 369-ward geographic detail without re-rendering background paths
 * when the user switches map metrics or selects one of the 3 demonstration wards.
 */
const StaticBackgroundWards = memo(function StaticBackgroundWards({
  paths,
}: {
  paths: ProjectedWardPath[];
}) {
  return (
    <g>
      {paths.map(({ uid, d }) => (
        <path
          key={uid}
          d={d}
          fill="#1e293b"
          fillOpacity={0.45}
          stroke="#090E16"
          strokeWidth={0.35}
        />
      ))}
    </g>
  );
});

/**
 * Isolated interactive spatial map section: owns mapMetric state locally so
 * switching metrics or selecting a ward never re-renders comparison sections 1–5
 * or the 366 background GBA ward polygons.
 */
const ThreeWardSpatialMapSection = memo(function ThreeWardSpatialMapSection({
  wards,
  activeWard,
  projected,
  boundariesLoading,
  onSelectWard,
}: {
  wards: DemoWardRecord[];
  activeWard: DemoWardRecord;
  projected: ProjectedBoundarySet | null;
  boundariesLoading: boolean;
  onSelectWard: (uid: string) => void;
}) {
  const [mapMetric, setMapMetric] = useState<MapMetricKey>("viirs_day");

  return (
    <section className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-wider text-sky-300/80">
            Spatial Context · Authoritative Nov 2025 GBA 369-Ward Boundaries
          </p>
          <h2 className="mt-0.5 text-sm font-semibold text-slate-100">
            Locate &amp; Inspect the Three Demonstration Wards
          </h2>
        </div>
        <div className="flex flex-wrap gap-1 font-mono text-[10px]">
          {(Object.keys(MAP_METRIC_LABELS) as MapMetricKey[]).map((k) => (
            <button
              key={k}
              type="button"
              onClick={() => setMapMetric(k)}
              className={`rounded border px-2 py-1 transition ${
                mapMetric === k
                  ? "border-sky-500/50 bg-sky-950/50 text-sky-100"
                  : "border-slate-800 bg-[#0B1019] text-slate-400 hover:text-slate-200"
              }`}
            >
              {MAP_METRIC_LABELS[k].label}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-3 grid gap-4 lg:grid-cols-[1fr_320px] lg:items-start">
        <div className="flex min-h-[340px] items-center justify-center rounded border border-slate-800 bg-[#070B12] p-2">
          {projected ? (
            <svg
              viewBox={`0 0 ${projected.viewW} ${projected.viewH}`}
              className="h-auto max-h-[340px] w-full"
              role="img"
              aria-label="Three demonstration wards located on GBA 369-ward map"
            >
              <StaticBackgroundWards paths={projected.backgroundPaths} />
              <g>
                {projected.demoPaths.map(({ uid, d }) => {
                  const isSel = uid === activeWard.ward_uid;
                  const fill = WARD_ACCENTS[uid]?.fill ?? "#38bdf8";
                  return (
                    <path
                      key={uid}
                      d={d}
                      fill={fill}
                      fillOpacity={isSel ? 1 : 0.78}
                      stroke={isSel ? "#ffffff" : "#f8fafc"}
                      strokeWidth={isSel ? 2 : 1.1}
                      onClick={() => onSelectWard(uid)}
                      className="cursor-pointer"
                    />
                  );
                })}
              </g>
            </svg>
          ) : (
            <p className="py-10 text-xs text-slate-400">
              {boundariesLoading
                ? "Loading authoritative 369 GBA ward boundaries..."
                : "GBA ward boundary geometry temporarily unavailable."}
            </p>
          )}
        </div>

        <div className="space-y-3">
          <div className="rounded border border-slate-800 bg-[#0B1019] p-3.5 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-slate-400">
                <MapPin className="h-3.5 w-3.5 text-sky-400" />
                Selected Ward · {MAP_METRIC_LABELS[mapMetric].label}
              </span>
            </div>
            <h3 className="mt-1 text-base font-semibold text-slate-100">
              {activeWard.ward_name}
            </h3>
            <p className="font-mono text-[11px] text-slate-400">
              {activeWard.corporation} Corp · {activeWard.ward_uid}
            </p>
            <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-50">
              {getMapMetricDisplay(activeWard, mapMetric)}
            </p>
            <div className="mt-3 space-y-1 border-t border-slate-800 pt-2.5 font-mono text-[11px] text-slate-300">
              <p>
                API: {fmtNum(activeWard.adaptation_priority_score, 1, " / 100")} (
                {activeWard.priority_category}, #{activeWard.gba_rank}/369)
              </p>
              <p>
                LISA: Day {activeWard.lisa_day_cluster} · Night {activeWard.lisa_night_cluster}
              </p>
              <p>
                Nearest Park (Walk):{" "}
                {activeWard.nearest_park_walk_m !== null
                  ? `${Math.round(activeWard.nearest_park_walk_m).toLocaleString()} m`
                  : "Unavailable"}
              </p>
            </div>
            <Link
              href={`/neighbourhood?ward=${encodeURIComponent(activeWard.ward_uid)}`}
              prefetch={false}
              className="mt-3 inline-flex w-full items-center justify-center gap-1.5 rounded border border-sky-500/40 bg-sky-950/30 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-900/40"
            >
              Open Full Ward Dossier <ExternalLink className="h-3.5 w-3.5" />
            </Link>
          </div>

          <div className="rounded border border-slate-800 bg-[#0B1019] p-3 text-[11px]">
            <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
              Quick Select ({MAP_METRIC_LABELS[mapMetric].label})
            </p>
            <div className="mt-2 space-y-1.5">
              {wards.map((w) => {
                const acc = WARD_ACCENTS[w.ward_uid] ?? WARD_ACCENTS.central_033;
                return (
                  <button
                    key={w.ward_uid}
                    type="button"
                    onClick={() => onSelectWard(w.ward_uid)}
                    className={`flex w-full items-center justify-between rounded border px-2.5 py-1.5 text-left transition ${
                      w.ward_uid === activeWard.ward_uid
                        ? `${acc.badge}`
                        : "border-slate-800 text-slate-300 hover:border-slate-600"
                    }`}
                  >
                    <span className="truncate font-medium">{w.ward_name}</span>
                    <span className="shrink-0 font-mono tabular-nums">
                      {getMapMetricDisplay(w, mapMetric)}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
});

/**
 * Memoized analytical comparison body (Sections 1–5 + Phase C + Phase D).
 * Depends solely on canonical API data so map clicks and matrix toggles never
 * trigger reconciliation of these sections.
 */
const ShowcaseAnalyticalBody = memo(function ShowcaseAnalyticalBody({
  data,
}: {
  data: ThreeWardDemonstrationResponse;
}) {
  const wards = data.wards;

  return (
    <>
      {/* Section 1: Urban Form & Physical Structure */}
      <section className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-4">
        <h2 className="text-sm font-semibold text-slate-100">
          Section 1 · Urban Form, Natural Environment &amp; Population Baseline
        </h2>
        <p className="mt-0.5 text-xs text-slate-400">
          OSM building footprints and ESA WorldCover built-up land cover are distinct measurements;
          WorldPop 2020 is a modelled linear baseline density.
        </p>
        <div className="mt-3 divide-y divide-slate-800/60">
          {URBAN_FORM_METRICS.map((m) => (
            <div
              key={m.label}
              className="grid gap-3 py-3 md:grid-cols-[220px_1fr] md:items-center"
            >
              <div>
                <p className="text-xs font-medium text-slate-200">{m.label}</p>
                <p className="font-mono text-[10px] text-slate-500">{m.source}</p>
              </div>
              <div className="space-y-1.5">
                {wards.map((w) => {
                  const val = m.get(w);
                  const acc = WARD_ACCENTS[w.ward_uid] ?? WARD_ACCENTS.central_033;
                  return (
                    <div key={w.ward_uid} className="flex items-center gap-2">
                      <span className={`w-28 truncate font-mono text-[10px] ${acc.text}`}>
                        {w.ward_name.split(" ")[0]}
                      </span>
                      <div className="h-2.5 flex-1 overflow-hidden rounded-sm bg-slate-900">
                        <div
                          className={`h-full rounded-sm ${acc.bar}`}
                          style={{ width: `${barWidth(val, m.max)}%` }}
                        />
                      </div>
                      <span className="w-28 text-right font-mono text-[11px] tabular-nums text-slate-200">
                        {m.fmt(val)}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Section 2: Historical Thermal Profile */}
      <section className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-4">
        <h2 className="text-sm font-semibold text-slate-100">
          Section 2 · Historical Surface Thermal Profile (Landsat ΔLST vs. VIIRS LST &amp; LISA)
        </h2>
        <p className="mt-0.5 text-xs text-slate-400">
          Landsat Track B (~10:30 AM, ~100 m native) is a scene-relative anomaly; NASA VIIRS
          VNP21A2.002 (~1:30 PM / ~1:30 AM, ~927 m native) is absolute radiometric skin temperature
          — neither is 2m air temperature or UTCI.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[700px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                <th className="py-2 pr-3 font-medium">Thermal Indicator</th>
                {wards.map((w) => (
                  <th
                    key={w.ward_uid}
                    className={`py-2 pr-3 font-medium ${(WARD_ACCENTS[w.ward_uid] ?? WARD_ACCENTS.central_033).text}`}
                  >
                    {w.ward_name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
              <tr>
                <td className="py-2 pr-3 font-sans text-slate-200">
                  Landsat Track B Daytime ΔLST (scene-relative)
                </td>
                {wards.map((w) => (
                  <td key={w.ward_uid} className="py-2 pr-3 text-slate-200">
                    {w.landsat_track_b_delta_lst_c !== null
                      ? `${w.landsat_track_b_delta_lst_c >= 0 ? "+" : ""}${w.landsat_track_b_delta_lst_c.toFixed(2)} °C`
                      : "Unavailable"}
                    {w.landsat_track_b_coverage !== null && w.landsat_track_b_coverage < 0.99 ? (
                      <span className="ml-1 text-[10px] text-amber-300">
                        ({Math.round(w.landsat_track_b_coverage * 100)}% cov)
                      </span>
                    ) : null}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="py-2 pr-3 font-sans text-slate-200">
                  VIIRS Daytime LST Median (2021–2025)
                </td>
                {wards.map((w) => (
                  <td key={w.ward_uid} className="py-2 pr-3 text-amber-200">
                    {fmtNum(w.viirs_day_lst_c, 2, " °C")}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="py-2 pr-3 font-sans text-slate-200">
                  VIIRS Pre-Monsoon Daytime LST (Mar–May)
                </td>
                {wards.map((w) => (
                  <td key={w.ward_uid} className="py-2 pr-3 text-amber-300">
                    {fmtNum(w.viirs_pre_monsoon_day_c, 2, " °C")}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="py-2 pr-3 font-sans text-slate-200">
                  VIIRS Nighttime LST Median (2021–2025)
                </td>
                {wards.map((w) => (
                  <td key={w.ward_uid} className="py-2 pr-3 text-rose-200">
                    {fmtNum(w.viirs_night_lst_c, 2, " °C")}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="py-2 pr-3 font-sans text-slate-200">
                  VIIRS Day–Night Surface Range
                </td>
                {wards.map((w) => (
                  <td key={w.ward_uid} className="py-2 pr-3 text-slate-300">
                    {fmtNum(w.viirs_day_night_diff_c, 2, " °C")}
                  </td>
                ))}
              </tr>
              <tr>
                <td className="py-2 pr-3 font-sans text-slate-200">
                  Anselin LISA Spatial Cluster (Day / Night)
                </td>
                {wards.map((w) => (
                  <td key={w.ward_uid} className="py-2 pr-3 text-slate-200">
                    Day <span className="font-semibold">{w.lisa_day_cluster}</span>
                    {w.lisa_day_q !== null && w.lisa_day_cluster !== "NS"
                      ? ` (q=${w.lisa_day_q})`
                      : ""}{" "}
                    · Night <span className="font-semibold">{w.lisa_night_cluster}</span>
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* Section 3 & 4: Vulnerability Profile + Accessibility Side-by-Side */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-4">
          <h2 className="text-sm font-semibold text-slate-100">
            Section 3 · Vulnerability &amp; Adaptation Priority (Stage 7)
          </h2>
          <p className="mt-0.5 text-[11px] text-slate-400">
            Equal weights (0.25H + 0.25E + 0.25S + 0.25A); #1 = highest priority; categories use
            fixed absolute thresholds (≥70 Very High, 55–70 High).
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                  <th className="py-1.5 pr-2 font-medium">Dimension</th>
                  {wards.map((w) => (
                    <th
                      key={w.ward_uid}
                      className={`py-1.5 pr-2 font-medium ${(WARD_ACCENTS[w.ward_uid] ?? WARD_ACCENTS.central_033).text}`}
                    >
                      {w.ward_name.split(" ")[0]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                {[
                  { label: "Heat Hazard (H)", get: (w: DemoWardRecord) => fmtNum(w.heat_hazard_score, 1) },
                  { label: "Population Exposure (E)", get: (w: DemoWardRecord) => fmtNum(w.population_exposure_score, 1) },
                  { label: "Heat Sensitivity (S)", get: (w: DemoWardRecord) => fmtNum(w.heat_sensitivity_score, 1) },
                  { label: "Adaptive Capacity Deficit (A)", get: (w: DemoWardRecord) => fmtNum(w.adaptive_capacity_deficit_score, 1) },
                  { label: "Green & Blue Cooling", get: (w: DemoWardRecord) => fmtNum(w.green_cooling_score, 1) },
                  { label: "Adaptation Priority Index", get: (w: DemoWardRecord) => `${fmtNum(w.adaptation_priority_score, 1)} / 100` },
                  { label: "Category & GBA Rank", get: (w: DemoWardRecord) => `${w.priority_category} (#${w.gba_rank}/369)` },
                  { label: "Data Completeness", get: (w: DemoWardRecord) => w.api_data_completeness },
                ].map((row) => (
                  <tr key={row.label}>
                    <td className="py-1.5 pr-2 font-sans text-slate-300">{row.label}</td>
                    {wards.map((w) => (
                      <td key={w.ward_uid} className="py-1.5 pr-2 text-slate-100">
                        {row.get(w)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-4">
          <h2 className="text-sm font-semibold text-slate-100">
            Section 4 · Walking-Network Accessibility &amp; Facilities
          </h2>
          <p className="mt-0.5 text-[11px] text-slate-400">
            Stage 3 OSM pedestrian street-network distances (distinct from Stage 14.3 polygon
            facility counts and straight-line geodesic proximity).
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                  <th className="py-1.5 pr-2 font-medium">Accessibility Metric</th>
                  {wards.map((w) => (
                    <th
                      key={w.ward_uid}
                      className={`py-1.5 pr-2 font-medium ${(WARD_ACCENTS[w.ward_uid] ?? WARD_ACCENTS.central_033).text}`}
                    >
                      {w.ward_name.split(" ")[0]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                {[
                  { label: "Accessibility Score", get: (w: DemoWardRecord) => `${fmtNum(w.network_accessibility_score, 1)} / 100` },
                  { label: "Street Connectivity", get: (w: DemoWardRecord) => `${fmtNum(w.network_connectivity_score, 1)} / 100` },
                  { label: "Nearest Park (Walk)", get: (w: DemoWardRecord) => w.nearest_park_walk_m !== null ? `${Math.round(w.nearest_park_walk_m).toLocaleString()} m` : "Unavailable" },
                  { label: "Nearest Hospital (Walk)", get: (w: DemoWardRecord) => w.nearest_hospital_walk_m !== null ? `${Math.round(w.nearest_hospital_walk_m).toLocaleString()} m` : "Unavailable" },
                  { label: "Accessibility Status", get: (w: DemoWardRecord) => `${w.accessibility_completeness} (${Math.round((w.accessibility_coverage ?? 0) * 100)}%)` },
                  { label: "Parks Inside Ward (Stage 14.3)", get: (w: DemoWardRecord) => String(w.parks_inside_ward) },
                  { label: "Healthcare Inside Ward", get: (w: DemoWardRecord) => String(w.healthcare_inside_ward) },
                ].map((row) => (
                  <tr key={row.label}>
                    <td className="py-1.5 pr-2 font-sans text-slate-300">{row.label}</td>
                    {wards.map((w) => (
                      <td key={w.ward_uid} className="py-1.5 pr-2 text-slate-100">
                        {row.get(w)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {/* Section 5: Adaptation Intervention Screening */}
      <section className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-4">
        <h2 className="text-sm font-semibold text-slate-100">
          Section 5 · Adaptation Intervention Screening (Stage 12.7)
        </h2>
        <p className="mt-0.5 text-xs text-slate-400">
          Rule-based screening hypotheses grounded in ward indicators. Suitability, confidence, and
          feasibility are kept strictly separate; no °C cooling or cost estimates are invented.
        </p>
        <div className="mt-3 grid gap-4 md:grid-cols-3">
          {wards.map((w) => {
            const acc = WARD_ACCENTS[w.ward_uid] ?? WARD_ACCENTS.central_033;
            return (
              <div key={w.ward_uid} className={`rounded-lg border bg-[#0B1019] p-3.5 ${acc.border}`}>
                <h3 className={`text-xs font-semibold ${acc.text}`}>{w.ward_name}</h3>
                <div className="mt-2.5 space-y-2.5">
                  {w.interventions.slice(0, 3).map((iv) => (
                    <div key={iv.intervention_id} className="rounded border border-slate-800 p-2.5 text-[11px]">
                      <p className="font-medium text-slate-100">{iv.name}</p>
                      <div className="mt-1 flex flex-wrap gap-1 font-mono text-[9px]">
                        <span className="rounded border border-emerald-500/40 bg-emerald-950/30 px-1.5 py-0.5 text-emerald-200">
                          {iv.suitability_category} ({iv.suitability_score?.toFixed(1)}/100)
                        </span>
                        <span className="rounded border border-sky-500/40 bg-sky-950/30 px-1.5 py-0.5 text-sky-200">
                          Conf: {iv.evidence_confidence}
                        </span>
                        <span className="rounded border border-amber-500/40 bg-amber-950/30 px-1.5 py-0.5 text-amber-200">
                          Site audit req.
                        </span>
                      </div>
                      <p className="mt-1 leading-4 text-slate-400">{iv.relevance_summary}</p>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Phase C: Why These Neighbourhoods Differ */}
      <section className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-5">
        <p className="font-mono text-[10px] uppercase tracking-wider text-violet-300/80">
          Evidence-Backed Synthesis · Strictly Observational (Non-Causal)
        </p>
        <h2 className="mt-0.5 text-base font-semibold text-slate-100">
          Why These Neighbourhoods Differ
        </h2>

        <div className="mt-4 grid gap-4 md:grid-cols-3">
          {data.why_neighbourhoods_differ.ward_profiles.map((p) => {
            const acc = WARD_ACCENTS[p.ward_uid] ?? WARD_ACCENTS.central_033;
            return (
              <div key={p.ward_uid} className="rounded border border-slate-800 bg-[#0B1019] p-3.5 text-xs">
                <span className={`font-mono text-[10px] uppercase ${acc.text}`}>{p.context_tag}</span>
                <h3 className="mt-0.5 font-semibold text-slate-100">{p.ward_name}</h3>
                <ul className="mt-2 list-disc space-y-1.5 pl-4 text-[11px] leading-4 text-slate-300">
                  {p.summary_points.map((pt, i) => (
                    <li key={i}>{pt}</li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>

        <div className="mt-4 grid gap-3 md:grid-cols-2">
          {[
            { title: "Most Pronounced Differences", items: data.why_neighbourhoods_differ.comparative_analysis.most_pronounced_differences },
            { title: "Attributes Associated with Thermal Patterns", items: data.why_neighbourhoods_differ.comparative_analysis.attributes_associated_with_thermal_patterns },
            { title: "Cross-Dataset Consistencies", items: data.why_neighbourhoods_differ.comparative_analysis.cross_dataset_consistencies },
            { title: "Where Datasets Disagree (Sensor & Definition Differences)", items: data.why_neighbourhoods_differ.comparative_analysis.where_datasets_disagree },
          ].map((blk) => (
            <div key={blk.title} className="rounded border border-slate-800 bg-[#0B1019] p-3.5 text-xs">
              <h3 className="font-mono text-[10px] uppercase tracking-wider text-slate-300">
                {blk.title}
              </h3>
              <ul className="mt-1.5 list-disc space-y-1.5 pl-4 text-[11px] leading-4 text-slate-300">
                {blk.items.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>

      {/* Phase D: What This Means for Adaptation Planning */}
      <section className="rounded-lg border border-emerald-500/30 bg-[#0F1622]/85 p-5">
        <p className="font-mono text-[10px] uppercase tracking-wider text-emerald-300/80">
          Decision-Oriented Summary · Prioritisation &amp; Investigation Only
        </p>
        <h2 className="mt-0.5 text-base font-semibold text-slate-100">
          What This Means for Adaptation Planning
        </h2>
        <div className="mt-4 grid gap-4 md:grid-cols-3">
          {data.adaptation_planning_summary.map((brief) => {
            const acc = WARD_ACCENTS[brief.ward_uid] ?? WARD_ACCENTS.central_033;
            return (
              <div key={brief.ward_uid} className={`rounded-lg border bg-[#0B1019] p-4 text-[11px] leading-4 ${acc.border}`}>
                <span className={`font-mono text-[10px] uppercase ${acc.text}`}>{brief.context_tag}</span>
                <h3 className="mt-0.5 text-sm font-semibold text-slate-100">{brief.ward_name}</h3>

                <div className="mt-3 space-y-2.5">
                  <div>
                    <p className="font-mono text-[9px] uppercase text-slate-400">1. Main Characteristics</p>
                    <ul className="mt-0.5 list-disc space-y-0.5 pl-3.5 text-slate-300">
                      {brief.main_environmental_characteristics.map((x, i) => <li key={i}>{x}</li>)}
                    </ul>
                  </div>
                  <div>
                    <p className="font-mono text-[9px] uppercase text-slate-400">2. Thermal Context</p>
                    <ul className="mt-0.5 list-disc space-y-0.5 pl-3.5 text-slate-300">
                      {brief.thermal_context.map((x, i) => <li key={i}>{x}</li>)}
                    </ul>
                  </div>
                  <div>
                    <p className="font-mono text-[9px] uppercase text-slate-400">3. Exposure &amp; Vulnerability</p>
                    <ul className="mt-0.5 list-disc space-y-0.5 pl-3.5 text-slate-300">
                      {brief.exposure_and_vulnerability.map((x, i) => <li key={i}>{x}</li>)}
                    </ul>
                  </div>
                  <div>
                    <p className="font-mono text-[9px] uppercase text-emerald-300/90">4. Potential Priorities</p>
                    <ul className="mt-0.5 list-disc space-y-0.5 pl-3.5 text-slate-200">
                      {brief.potential_adaptation_priorities.map((x, i) => <li key={i}>{x}</li>)}
                    </ul>
                  </div>
                  <div>
                    <p className="font-mono text-[9px] uppercase text-amber-300/90">5. Evidence Gaps Before Action</p>
                    <ul className="mt-0.5 list-disc space-y-0.5 pl-3.5 text-slate-400">
                      {brief.evidence_gaps.map((x, i) => <li key={i}>{x}</li>)}
                    </ul>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </>
  );
});

/**
 * Isolated Evidence Provenance Matrix & Scientific Qualifications section.
 * Owns showMatrix state locally so expanding the 51-row table never re-renders
 * the SVG map or Sections 1–5.
 */
const EvidenceMatrixSection = memo(function EvidenceMatrixSection({
  evidenceMatrix,
  scientificQualifications,
}: {
  evidenceMatrix: EvidenceMatrixRow[];
  scientificQualifications: string[];
}) {
  const [showMatrix, setShowMatrix] = useState(false);

  return (
    <section className="rounded-lg border border-slate-800 bg-[#0B1019] p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-slate-300">
          <Info className="h-3.5 w-3.5" /> Structured Evidence Provenance Matrix (
          {evidenceMatrix.length} Canonical Records)
        </p>
        <button
          type="button"
          onClick={() => setShowMatrix((v) => !v)}
          className="inline-flex items-center gap-1 font-mono text-[11px] text-sky-300 hover:text-sky-200"
        >
          {showMatrix ? (
            <>
              Hide Matrix <ChevronUp className="h-3.5 w-3.5" />
            </>
          ) : (
            <>
              Inspect Full Matrix <ChevronDown className="h-3.5 w-3.5" />
            </>
          )}
        </button>
      </div>

      {showMatrix ? (
        <div className="mt-3 max-h-[360px] overflow-auto">
          <table className="w-full min-w-[760px] border-collapse text-left text-[11px]">
            <thead>
              <tr className="border-b border-slate-800 font-mono text-[10px] text-slate-400">
                <th className="py-1.5 pr-2">Ward</th>
                <th className="py-1.5 pr-2">Attribute</th>
                <th className="py-1.5 pr-2">Value</th>
                <th className="py-1.5 pr-2">Source &amp; Vintage</th>
                <th className="py-1.5">Coverage</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/50">
              {evidenceMatrix.map((r, i) => (
                <tr key={`${r.ward_uid}-${r.attribute}-${i}`}>
                  <td className="py-1.5 pr-2 font-mono text-slate-300">{r.ward_uid}</td>
                  <td className="py-1.5 pr-2 text-slate-200">{r.attribute}</td>
                  <td className="py-1.5 pr-2 font-mono tabular-nums text-slate-100">
                    {r.value !== null ? `${r.value} ${r.unit}` : "Unavailable"}
                  </td>
                  <td className="py-1.5 pr-2 text-slate-400">
                    {r.source} · {r.source_year}
                  </td>
                  <td className="py-1.5 font-mono text-slate-400">
                    {r.coverage_fraction !== null
                      ? `${Math.round(r.coverage_fraction * 100)}% (${r.completeness_status})`
                      : r.completeness_status}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <div className="mt-4 flex items-start gap-2 rounded border border-amber-500/30 bg-amber-950/15 p-3 text-[11px] leading-4 text-amber-200/90">
        <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
        <div>
          <p className="font-mono text-[10px] uppercase tracking-wider text-amber-300">
            Scientific Qualifications &amp; Epistemic Boundaries
          </p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {scientificQualifications.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
});

export default function ThreeWardShowcasePanel() {
  const { scenario } = useScenario();
  const [data, setData] = useState<ThreeWardDemonstrationResponse | null>(null);
  const [boundaries, setBoundaries] = useState<UrbanWardBoundariesResponse | null>(null);
  const [boundariesLoading, setBoundariesLoading] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedUid, setSelectedUid] = useState<string>("central_033");

  // Fetch canonical 3-ward demonstration data (43.8 KB) independently so content renders immediately
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    fetchThreeWardDemonstration(
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      { signal: controller.signal },
    )
      .then((demoRes) => {
        setData(demoRes);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || isIntentionalAbortError(err)) return;
        setError(err instanceof Error ? err.message : "Failed to load three-ward demonstration.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [scenario.year, scenario.ssp, scenario.model, scenario.month]);

  // Fetch static 369 GBA ward boundaries once on mount (does not depend on CMIP6 scenario)
  useEffect(() => {
    const controller = new AbortController();
    setBoundariesLoading(true);
    fetchUrbanWardBoundaries({ signal: controller.signal })
      .then((bndRes) => {
        if (!controller.signal.aborted) setBoundaries(bndRes);
      })
      .catch(() => {
        // Non-fatal: map container shows honest unavailable message without blocking tables
      })
      .finally(() => {
        if (!controller.signal.aborted) setBoundariesLoading(false);
      });
    return () => controller.abort();
  }, []);

  const demoUids = useMemo(() => new Set((data?.wards ?? []).map((w) => w.ward_uid)), [data]);

  const projected = useMemo<ProjectedBoundarySet | null>(() => {
    const features = boundaries?.wards_geojson?.features;
    if (!features?.length) return null;
    let minLon = Infinity;
    let maxLon = -Infinity;
    let minLat = Infinity;
    let maxLat = -Infinity;
    for (const feat of features) {
      for (const poly of extractPolygons(feat.geometry as { type: string; coordinates: unknown })) {
        for (const ring of poly) {
          for (const [lon, lat] of ring) {
            if (lon < minLon) minLon = lon;
            if (lon > maxLon) maxLon = lon;
            if (lat < minLat) minLat = lat;
            if (lat > maxLat) maxLat = lat;
          }
        }
      }
    }
    if (!Number.isFinite(minLon)) return null;
    const cosLat = Math.cos((((minLat + maxLat) / 2) * Math.PI) / 180);
    const widthDeg = (maxLon - minLon) * cosLat;
    const heightDeg = maxLat - minLat;
    const pad = 16;
    const viewW = 520;
    const viewH = Math.round((heightDeg / Math.max(widthDeg, 1e-6)) * (viewW - pad * 2) + pad * 2);
    const scale = (viewW - pad * 2) / Math.max(widthDeg, 1e-6);

    const projectPt = (lon: number, lat: number): [number, number] => [
      pad + (lon - minLon) * cosLat * scale,
      pad + (maxLat - lat) * scale,
    ];

    const backgroundPaths: ProjectedWardPath[] = [];
    const demoPaths: ProjectedWardPath[] = [];
    for (const feat of features) {
      const props = (feat.properties ?? {}) as Record<string, unknown>;
      const uid = String(props.gba_ward_uid ?? "");
      const parts: string[] = [];
      for (const poly of extractPolygons(feat.geometry as { type: string; coordinates: unknown })) {
        for (const ring of poly) {
          if (ring.length < 3) continue;
          const cmd = ring
            .map(([lon, lat], idx) => {
              const [x, y] = projectPt(lon, lat);
              return `${idx === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
            })
            .join("");
          parts.push(`${cmd}Z`);
        }
      }
      const item = { uid, d: parts.join(" ") };
      if (demoUids.has(uid)) {
        demoPaths.push(item);
      } else {
        backgroundPaths.push(item);
      }
    }
    return { viewW, viewH, backgroundPaths, demoPaths };
  }, [boundaries, demoUids]);

  if (loading) {
    return (
      <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        <div className="rounded-lg border border-slate-800 bg-[#0F1622] p-5">
          <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
            Stage 18 · Evidence-Based Urban Climate Adaptation Demonstration
          </p>
          <p className="mt-2 text-xs text-slate-300">
            Retrieving live canonical evidence for Dharmaraya Swamy Temple Ward, Sadashiva Nagara,
            and Basavanapura...
          </p>
          <div className="mt-4 grid gap-3 md:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className="h-20 animate-pulse rounded-lg border border-slate-800 bg-[#0B1019]"
              />
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-8">
        <div className="rounded border border-rose-500/30 bg-rose-950/20 p-4 text-xs text-rose-200">
          {error ?? "Three-ward demonstration unavailable."}
        </div>
      </div>
    );
  }

  const wards = data.wards;
  const activeWard: DemoWardRecord =
    wards.find((w) => w.ward_uid === selectedUid) ?? wards[0];

  return (
    <div className="mx-auto max-w-6xl space-y-8 px-4 py-6 sm:px-6">
      {/* Executive Header */}
      <header className="rounded-lg border border-slate-800 bg-[#0F1622] p-5">
        <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
          Stage 18 · Evidence-Based Urban Climate Adaptation Demonstration
        </p>
        <h1 className="mt-1 text-xl font-semibold text-slate-50">
          Three Contrasting Bengaluru Wards: From Urban Form to Adaptation Intelligence
        </h1>
        <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-400">
          Comparing <strong className="text-sky-300">Dharmaraya Swamy Temple Ward</strong> (dense
          historic core), <strong className="text-emerald-300">Sadashiva Nagara</strong> (greener
          urban morphology), and <strong className="text-amber-300">Basavanapura</strong> (eastern
          peri-urban transition) using live canonical API outputs — explaining physical structure,
          historical heat, exposure, accessibility, and adaptation screening hypotheses without
          inventing causal cooling claims.
        </p>

        {/* 3 Ward Identity Cards */}
        <div className="mt-4 grid gap-3 md:grid-cols-3">
          {wards.map((w) => {
            const acc = WARD_ACCENTS[w.ward_uid] ?? WARD_ACCENTS.central_033;
            const isSelected = w.ward_uid === activeWard.ward_uid;
            return (
              <div
                key={w.ward_uid}
                onClick={() => setSelectedUid(w.ward_uid)}
                className={`cursor-pointer rounded-lg border bg-[#0B1019] p-3.5 transition ${
                  isSelected ? `${acc.border} ring-1 ring-white/20` : "border-slate-800 hover:border-slate-600"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className={`font-mono text-[10px] uppercase tracking-wider ${acc.text}`}>
                      {w.context_tag}
                    </span>
                    <h2 className="mt-0.5 text-sm font-semibold text-slate-100">{w.ward_name}</h2>
                    <p className="font-mono text-[10px] text-slate-400">
                      {w.corporation} Corp · {w.ward_uid} · {w.ward_area_km2.toFixed(2)} km² ·{" "}
                      {w.intersecting_h3_cell_count} H3 cells
                    </p>
                  </div>
                  <Link
                    href={`/neighbourhood?ward=${encodeURIComponent(w.ward_uid)}`}
                    prefetch={false}
                    className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-700 px-2 py-1 text-[10px] text-slate-300 hover:border-slate-500 hover:text-white"
                  >
                    Dossier <ExternalLink className="h-3 w-3" />
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
      </header>

      {/* Phase E: Interactive 3-Ward Spatial Map (isolated memoized component) */}
      <ThreeWardSpatialMapSection
        wards={wards}
        activeWard={activeWard}
        projected={projected}
        boundariesLoading={boundariesLoading}
        onSelectWard={setSelectedUid}
      />

      {/* Sections 1–5 + Phase C + Phase D (memoized against map/matrix state) */}
      <ShowcaseAnalyticalBody data={data} />

      {/* Collapsible Structured Evidence Matrix + Scientific Qualifications */}
      <EvidenceMatrixSection
        evidenceMatrix={data.evidence_matrix}
        scientificQualifications={data.scientific_qualifications}
      />
    </div>
  );
}
