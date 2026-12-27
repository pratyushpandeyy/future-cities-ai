"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import {
  fetchUrbanWardBoundaries,
  isIntentionalAbortError,
  type LisaClusterType,
  type LisaSummaryBlock,
  type LisaWardClusterItem,
  type UrbanWardBoundariesResponse,
} from "@/lib/api";

interface GbaLisaClusterMapProps {
  dayBlock: LisaSummaryBlock;
  nightBlock: LisaSummaryBlock;
}

const CLUSTER_COLORS: Record<LisaClusterType, { fill: string; label: string; dot: string }> = {
  HH: { fill: "#e11d48", label: "High-High (Warm cluster)", dot: "bg-rose-600" },
  LL: { fill: "#0284c7", label: "Low-Low (Cool cluster)", dot: "bg-sky-600" },
  HL: { fill: "#f59e0b", label: "High-Low (Warm outlier)", dot: "bg-amber-500" },
  LH: { fill: "#10b981", label: "Low-High (Cool outlier)", dot: "bg-emerald-500" },
  NS: { fill: "#1e293b", label: "Not significant (p ≥ 0.05)", dot: "bg-slate-700" },
};

type Position = [number, number];
type Ring = Position[];
type PolygonCoords = Ring[];

function extractPolygons(geometry: { type: string; coordinates: unknown }): PolygonCoords[] {
  if (geometry.type === "Polygon") {
    return [geometry.coordinates as PolygonCoords];
  }
  if (geometry.type === "MultiPolygon") {
    return geometry.coordinates as PolygonCoords[];
  }
  return [];
}

export default function GbaLisaClusterMap({
  dayBlock,
  nightBlock,
}: GbaLisaClusterMapProps) {
  const [period, setPeriod] = useState<"day" | "night">("night");
  const [boundaries, setBoundaries] = useState<UrbanWardBoundariesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [hoveredUid, setHoveredUid] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    fetchUrbanWardBoundaries({ signal: controller.signal })
      .then((res) => setBoundaries(res))
      .catch((err: unknown) => {
        if (controller.signal.aborted || isIntentionalAbortError(err)) return;
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  const activeBlock = period === "day" ? dayBlock : nightBlock;

  const wardLookup = useMemo(() => {
    const m = new Map<string, LisaWardClusterItem>();
    for (const w of activeBlock.wards) {
      m.set(w.ward_uid, w);
    }
    return m;
  }, [activeBlock]);

  const projected = useMemo(() => {
    const features = boundaries?.wards_geojson?.features;
    if (!features?.length) return null;
    let minLon = Infinity;
    let maxLon = -Infinity;
    let minLat = Infinity;
    let maxLat = -Infinity;

    for (const feat of features) {
      const polys = extractPolygons(feat.geometry as { type: string; coordinates: unknown });
      for (const poly of polys) {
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

    const projectPt = (lon: number, lat: number): [number, number] => {
      const x = pad + (lon - minLon) * cosLat * scale;
      const y = pad + (maxLat - lat) * scale;
      return [x, y];
    };

    const items = features.map((feat) => {
      const props = (feat.properties ?? {}) as Record<string, unknown>;
      const uid = String(props.gba_ward_uid ?? "");
      const polys = extractPolygons(feat.geometry as { type: string; coordinates: unknown });
      const parts: string[] = [];
      for (const poly of polys) {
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
      return { uid, d: parts.join(" ") };
    });

    return { viewW, viewH, items };
  }, [boundaries]);

  const hoveredWard = hoveredUid ? wardLookup.get(hoveredUid) ?? null : null;

  return (
    <div className="mt-4 rounded-lg border border-slate-800/90 bg-[#0B1019] p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-wider text-violet-300/80">
            GBA 369-Ward LISA Choropleth (Authoritative Nov 2025 Boundaries)
          </p>
          <p className="mt-0.5 text-xs text-slate-400">
            Hover any ward to inspect Local Moran&apos;s I &amp; significance; click to open its
            Ward Dossier. Clusters reflect spatial co-location, not causality.
          </p>
        </div>

        <div
          className="inline-flex rounded-md border border-slate-800 bg-[#0F1622] p-0.5 font-mono text-[11px]"
          role="group"
          aria-label="LISA choropleth thermal view"
        >
          <button
            type="button"
            onClick={() => setPeriod("day")}
            aria-pressed={period === "day"}
            className={`rounded px-2.5 py-1 transition ${
              period === "day"
                ? "bg-amber-600/30 text-amber-100"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Daytime VIIRS LST
          </button>
          <button
            type="button"
            onClick={() => setPeriod("night")}
            aria-pressed={period === "night"}
            className={`rounded px-2.5 py-1 transition ${
              period === "night"
                ? "bg-violet-600/30 text-violet-100"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Nighttime VIIRS LST
          </button>
        </div>
      </div>

      <div className="mt-3 grid gap-4 lg:grid-cols-[1fr_260px] lg:items-start">
        <div className="flex items-center justify-center rounded border border-slate-800/80 bg-[#070B12] p-2">
          {loading ? (
            <p className="py-12 text-xs text-slate-400">Loading 369 GBA ward boundaries...</p>
          ) : projected ? (
            <svg
              viewBox={`0 0 ${projected.viewW} ${projected.viewH}`}
              className="h-auto max-h-[380px] w-full"
              role="img"
              aria-label={`GBA 369-ward LISA cluster map for ${activeBlock.variable_label}`}
            >
              {projected.items.map(({ uid, d }) => {
                const info = wardLookup.get(uid);
                const ctype: LisaClusterType = info?.cluster_type ?? "NS";
                const fill = CLUSTER_COLORS[ctype].fill;
                const isHovered = hoveredUid === uid;
                return (
                  <Link
                    key={uid}
                    href={`/neighbourhood?ward=${encodeURIComponent(uid)}`}
                    prefetch={false}
                  >
                    <path
                      d={d}
                      fill={fill}
                      fillOpacity={ctype === "NS" ? 0.55 : 0.88}
                      stroke={isHovered ? "#f8fafc" : "#090E16"}
                      strokeWidth={isHovered ? 1.6 : 0.45}
                      onMouseEnter={() => setHoveredUid(uid)}
                      onMouseLeave={() => setHoveredUid(null)}
                      className="cursor-pointer transition-opacity hover:opacity-100"
                    />
                  </Link>
                );
              })}
            </svg>
          ) : (
            <p className="py-12 text-xs text-slate-500">Ward boundaries unavailable.</p>
          )}
        </div>

        {/* Legend & Hover Inspector */}
        <div className="space-y-3 text-xs">
          <div className="rounded border border-slate-800/80 bg-[#0F1622]/80 p-3">
            <p className="font-mono text-[10px] uppercase tracking-wider text-slate-300">
              LISA Classes ({activeBlock.variable_label})
            </p>
            <ul className="mt-2 space-y-1.5 font-mono text-[11px]">
              {(["HH", "LL", "HL", "LH", "NS"] as LisaClusterType[]).map((k) => (
                <li key={k} className="flex items-center justify-between gap-2 text-slate-300">
                  <span className="flex items-center gap-2">
                    <span className={`inline-block h-2.5 w-2.5 rounded-sm ${CLUSTER_COLORS[k].dot}`} />
                    <span className="font-sans text-[11px]">{CLUSTER_COLORS[k].label}</span>
                  </span>
                  <span className="tabular-nums text-slate-400">
                    {activeBlock.counts_by_cluster[k] ?? 0}
                  </span>
                </li>
              ))}
            </ul>
            <p className="mt-2 border-t border-slate-800 pt-2 font-mono text-[10px] text-slate-500">
              n=369 wards · {activeBlock.permutations} conditional perms ·{" "}
              {activeBlock.fdr_significant_count} BH-FDR sig. (q&lt;0.05)
            </p>
          </div>

          <div className="rounded border border-slate-800/80 bg-[#0F1622]/80 p-3">
            <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
              Ward Inspector
            </p>
            {hoveredWard ? (
              <div className="mt-1.5 space-y-1">
                <p className="font-medium text-slate-100">{hoveredWard.ward_name}</p>
                <p className="font-mono text-[10px] text-slate-400">
                  {hoveredWard.corporation} Corp · {hoveredWard.ward_uid}
                </p>
                <p className="font-mono text-[11px] text-slate-200 tabular-nums">
                  LST: {hoveredWard.value !== null ? `${hoveredWard.value.toFixed(2)} °C` : "—"} ·
                  Cluster: <span className="font-semibold">{hoveredWard.cluster_type}</span>
                </p>
                <p className="font-mono text-[10px] text-slate-400 tabular-nums">
                  Local I: {hoveredWard.local_i !== null ? hoveredWard.local_i.toFixed(3) : "—"} ·
                  p={hoveredWard.p_value !== null ? hoveredWard.p_value.toFixed(4) : "—"} ·
                  q={hoveredWard.fdr_q_value !== null ? hoveredWard.fdr_q_value : "—"}
                </p>
              </div>
            ) : (
              <p className="mt-1.5 text-[11px] text-slate-500">
                Hover a ward polygon to inspect its Local Moran&apos;s I statistic and cluster
                classification.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
