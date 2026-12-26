"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeftRight, Info } from "lucide-react";
import {
  fetchWardAttributeProfile,
  isIntentionalAbortError,
  type AttributeMetricItem,
  type WardAttributeProfileResponse,
} from "@/lib/api";

interface WardAttributeProfileSectionProps {
  wardUid: string;
}

function fmtAttrValue(item: AttributeMetricItem): string {
  if (item.value === null || !Number.isFinite(item.value)) {
    return "Unavailable";
  }
  if (item.unit === "people/km²") {
    return `${Math.round(item.value).toLocaleString()} ${item.unit}`;
  }
  if (item.unit === "°C (ΔLST)") {
    const sign = item.value > 0 ? "+" : "";
    return `${sign}${item.value.toFixed(2)} °C`;
  }
  if (item.unit === "%") {
    return `${item.value.toFixed(1)}%`;
  }
  if (item.unit === "m" || item.unit === "nodes/km²") {
    return `${item.value.toFixed(1)} ${item.unit}`;
  }
  return `${item.value.toFixed(2)} ${item.unit}`;
}

function fmtMedianValue(item: AttributeMetricItem): string | null {
  if (item.city_ward_median === null || !Number.isFinite(item.city_ward_median)) {
    return null;
  }
  if (item.unit === "people/km²") {
    return `${Math.round(item.city_ward_median).toLocaleString()} /km²`;
  }
  if (item.unit === "%") {
    return `${item.city_ward_median.toFixed(1)}%`;
  }
  if (item.unit === "°C (ΔLST)") {
    const sign = item.city_ward_median > 0 ? "+" : "";
    return `${sign}${item.city_ward_median.toFixed(2)} °C`;
  }
  return `${item.city_ward_median.toFixed(1)} ${item.unit}`;
}

function AttributeCard({ item }: { item: AttributeMetricItem }) {
  const medianStr = fmtMedianValue(item);
  const covPct =
    item.valid_area_coverage_fraction !== null
      ? `${Math.round(item.valid_area_coverage_fraction * 100)}%`
      : "—";
  const badgeClass =
    item.completeness_status === "complete"
      ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-200"
      : item.completeness_status === "partial"
        ? "border-amber-500/40 bg-amber-950/40 text-amber-200"
        : "border-slate-700 bg-slate-900 text-slate-400";

  return (
    <div className="rounded-md border border-slate-800/80 bg-[#0F1622]/80 p-3.5">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-medium text-slate-300">{item.label}</p>
        <span
          className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider ${badgeClass}`}
        >
          {item.completeness_status}
        </span>
      </div>
      <p className="mt-1.5 font-mono text-lg font-semibold tabular-nums text-slate-100">
        {fmtAttrValue(item)}
      </p>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[10px] text-slate-400 tabular-nums">
        {medianStr ? <span>GBA median: {medianStr}</span> : null}
        <span>Coverage: {covPct}</span>
        <span>
          {item.contributing_cell_count} valid
          {item.missing_cell_count > 0 ? ` / ${item.missing_cell_count} missing` : ""} H3
        </span>
      </div>
      <p className="mt-2 border-t border-slate-800/70 pt-2 text-[11px] leading-4 text-slate-400">
        <span className="text-slate-300">{item.source}</span> · {item.data_period} ·{" "}
        {item.native_resolution}
      </p>
      <p className="mt-1 text-[10px] leading-3.5 text-slate-500">{item.limitation_note}</p>
    </div>
  );
}

function AttributeGroupBlock({
  eyebrow,
  title,
  accentClass,
  items,
}: {
  eyebrow: string;
  title: string;
  accentClass: string;
  items: AttributeMetricItem[];
}) {
  return (
    <div className="mt-5">
      <p className={`font-mono text-[10px] uppercase tracking-wider ${accentClass}`}>
        {eyebrow}
      </p>
      <h3 className="mt-0.5 text-sm font-medium text-slate-100">{title}</h3>
      <div className="mt-2.5 grid gap-3 sm:grid-cols-2">
        {items.map((item) => (
          <AttributeCard key={item.key} item={item} />
        ))}
      </div>
    </div>
  );
}

export default function WardAttributeProfileSection({
  wardUid,
}: WardAttributeProfileSectionProps) {
  const [profile, setProfile] = useState<WardAttributeProfileResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    fetchWardAttributeProfile(wardUid, { signal: controller.signal })
      .then((res) => setProfile(res))
      .catch((err: unknown) => {
        if (controller.signal.aborted || isIntentionalAbortError(err)) return;
        setError(err instanceof Error ? err.message : "Failed to load physical attributes.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [wardUid]);

  return (
    <section className="mt-8 border-t border-slate-800/80 pt-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="font-mono text-[11px] uppercase tracking-wider text-sky-300/80">
            Stage 15 · Physical Neighbourhood Characteristics
          </p>
          <h2 className="mt-1 text-lg font-medium text-slate-100">
            Ward Physical Attribute Profile
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Observed physical urban form, land cover, terrain, and population context — kept
            separate from satellite thermal observations and composite vulnerability indices.
          </p>
        </div>
        <Link
          href={`/compare?mode=wards&wardA=${encodeURIComponent(wardUid)}`}
          className="inline-flex items-center gap-1.5 rounded border border-sky-500/40 bg-sky-950/30 px-3 py-1.5 text-xs font-medium text-sky-200 transition hover:bg-sky-900/40"
        >
          <ArrowLeftRight className="h-3.5 w-3.5" />
          Compare with another ward
        </Link>
      </div>

      {loading ? (
        <div className="mt-4 rounded border border-slate-800 bg-[#0F1622]/60 p-4 text-xs text-slate-400">
          Loading ward physical attributes...
        </div>
      ) : error ? (
        <div className="mt-4 rounded border border-rose-500/30 bg-rose-950/20 p-4 text-xs text-rose-200">
          {error}
        </div>
      ) : profile ? (
        <>
          {profile.morphology_gap_area_fraction > 0 ? (
            <div className="mt-3 flex items-start gap-2 rounded border border-amber-500/30 bg-amber-950/20 px-3 py-2 text-[11px] text-amber-200">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
              <span>
                OSM building completeness notice:{" "}
                {Math.round(profile.morphology_gap_area_fraction * 100)}% of this ward&apos;s
                area intersects H3 cells flagged with a potential OSM building footprint gap.
                Compare Building Footprint Coverage alongside ESA WorldCover Built-Up Land Cover.
              </span>
            </div>
          ) : null}

          <AttributeGroupBlock
            eyebrow="Physical Structure · OSM & WorldCover"
            title="Urban Form"
            accentClass="text-sky-300/80"
            items={profile.urban_form}
          />

          <AttributeGroupBlock
            eyebrow="Land Cover · ESA WorldCover v200 (2021, 10 m)"
            title="Natural Environment"
            accentClass="text-emerald-300/80"
            items={profile.natural_environment}
          />

          <AttributeGroupBlock
            eyebrow="Elevation, Slope & Baseline Density"
            title="Terrain & Population"
            accentClass="text-violet-300/80"
            items={profile.terrain_and_population}
          />

          <AttributeGroupBlock
            eyebrow="Separated Satellite Skin-Temperature Observations (Not 2m Air Temp)"
            title="Thermal Context"
            accentClass="text-amber-300/80"
            items={profile.thermal_context}
          />

          <div className="mt-4 rounded border border-slate-800/80 bg-[#0B1019] p-3 text-[11px] leading-4 text-slate-400">
            <p className="font-mono text-[10px] uppercase tracking-wider text-slate-300">
              Measurement &amp; Aggregation Disclosures
            </p>
            <ul className="mt-1.5 list-disc space-y-1 pl-4">
              {profile.scientific_disclosures.map((d, i) => (
                <li key={i}>{d}</li>
              ))}
            </ul>
          </div>
        </>
      ) : null}
    </section>
  );
}
