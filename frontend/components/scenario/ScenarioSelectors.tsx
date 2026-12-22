"use client";

import {
  MODEL_OPTIONS,
  MONTH_OPTIONS,
  PERIOD_OPTIONS,
  SSP_OPTIONS,
  type Cmip6Model,
  type Cmip6ScenarioSelection,
  type Cmip6Ssp,
} from "@/lib/scenario/scenarioConfig";

export interface ScenarioSelectorsProps {
  value: Cmip6ScenarioSelection;
  onChange: (next: Cmip6ScenarioSelection) => void;
  showSsp?: boolean;
  showModel?: boolean;
  showPeriod?: boolean;
  showMonth?: boolean;
  layout?: "grid" | "inline";
  ariaPrefix?: string;
}

/**
 * Reusable CMIP6 climate scenario selector controls supporting configurable
 * visibility and compact inline vs. structured grid layouts.
 */
export default function ScenarioSelectors({
  value,
  onChange,
  showSsp = true,
  showModel = true,
  showPeriod = true,
  showMonth = true,
  layout = "inline",
  ariaPrefix = "CMIP6",
}: ScenarioSelectorsProps) {
  const idPrefix =
    ariaPrefix
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "cmip6";

  if (layout === "grid") {
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {showSsp ? (
          <div>
            <label className="block text-[11px] font-medium text-slate-400">
              Emissions Pathway (SSP)
            </label>
            <div className="mt-1.5 grid grid-cols-4 gap-1">
              {SSP_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => onChange({ ...value, ssp: opt.value })}
                  className={`rounded border px-1.5 py-1.5 font-mono text-[11px] transition-colors ${
                    value.ssp === opt.value
                      ? "border-slate-400 bg-slate-800 text-slate-50"
                      : "border-slate-800 bg-[#0B111A] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {showModel ? (
          <div>
            <label
              htmlFor={`${idPrefix}-model`}
              className="block text-[11px] font-medium text-slate-400"
            >
              Climate Model (3-GCM Subset)
            </label>
            <select
              id={`${idPrefix}-model`}
              name={`${idPrefix}-model`}
              value={value.model}
              onChange={(e) =>
                onChange({ ...value, model: e.target.value as Cmip6Model })
              }
              aria-label={`${ariaPrefix} climate model`}
              className="mt-1.5 w-full rounded border border-slate-800 bg-[#0B111A] px-2.5 py-1.5 text-xs text-slate-100 focus:border-slate-600 focus:outline-none"
            >
              {MODEL_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        {showPeriod ? (
          <div>
            <label className="block text-[11px] font-medium text-slate-400">
              20-Year Climatology Period
            </label>
            <div className="mt-1.5 grid grid-cols-4 gap-1">
              {PERIOD_OPTIONS.map((opt) => (
                <button
                  key={opt.year}
                  type="button"
                  onClick={() => onChange({ ...value, year: opt.year })}
                  className={`rounded border px-1 py-1.5 font-mono text-[10px] transition-colors ${
                    value.year === opt.year
                      ? "border-slate-400 bg-slate-800 text-slate-50"
                      : "border-slate-800 bg-[#0B111A] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {showMonth ? (
          <div>
            <label
              htmlFor={`${idPrefix}-month`}
              className="block text-[11px] font-medium text-slate-400"
            >
              Month
            </label>
            <select
              id={`${idPrefix}-month`}
              name={`${idPrefix}-month`}
              value={value.month}
              onChange={(e) =>
                onChange({ ...value, month: Number(e.target.value) })
              }
              aria-label={`${ariaPrefix} month`}
              className="mt-1.5 w-full rounded border border-slate-800 bg-[#0B111A] px-2.5 py-1.5 text-xs text-slate-100 focus:border-slate-600 focus:outline-none"
            >
              {MONTH_OPTIONS.map((opt) => (
                <option key={opt.month} value={opt.month}>
                  {opt.label} (Month {opt.month})
                </option>
              ))}
            </select>
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      {showSsp ? (
        <select
          id={`${idPrefix}-ssp`}
          name={`${idPrefix}-ssp`}
          value={value.ssp}
          onChange={(e) =>
            onChange({ ...value, ssp: e.target.value as Cmip6Ssp })
          }
          className="rounded border border-slate-700 bg-[#0B111A] px-2 py-1 font-mono text-[11px] text-slate-100 focus:border-slate-500 focus:outline-none"
          aria-label={`${ariaPrefix} SSP pathway`}
        >
          {SSP_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : null}

      {showPeriod ? (
        <select
          id={`${idPrefix}-period`}
          name={`${idPrefix}-period`}
          value={value.year}
          onChange={(e) => onChange({ ...value, year: Number(e.target.value) })}
          className="rounded border border-slate-700 bg-[#0B111A] px-2 py-1 font-mono text-[11px] text-slate-100 focus:border-slate-500 focus:outline-none"
          aria-label={`${ariaPrefix} period`}
        >
          {PERIOD_OPTIONS.map((o) => (
            <option key={o.year} value={o.year}>
              {o.label}
            </option>
          ))}
        </select>
      ) : null}

      {showMonth ? (
        <select
          id={`${idPrefix}-month`}
          name={`${idPrefix}-month`}
          value={value.month}
          onChange={(e) =>
            onChange({ ...value, month: Number(e.target.value) })
          }
          className="rounded border border-slate-700 bg-[#0B111A] px-2 py-1 font-mono text-[11px] text-slate-100 focus:border-slate-500 focus:outline-none"
          aria-label={`${ariaPrefix} month`}
        >
          {MONTH_OPTIONS.map((o) => (
            <option key={o.month} value={o.month}>
              {o.label}
            </option>
          ))}
        </select>
      ) : null}

      {showModel ? (
        <select
          id={`${idPrefix}-model`}
          name={`${idPrefix}-model`}
          value={value.model}
          onChange={(e) =>
            onChange({ ...value, model: e.target.value as Cmip6Model })
          }
          className="rounded border border-slate-700 bg-[#0B111A] px-2 py-1 text-[11px] text-slate-100 focus:border-slate-500 focus:outline-none"
          aria-label={`${ariaPrefix} model`}
        >
          {MODEL_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : null}
    </div>
  );
}
