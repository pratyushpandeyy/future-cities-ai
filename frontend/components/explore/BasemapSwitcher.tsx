"use client";

import { useEffect, useState } from "react";
import { Box, Globe, Map as MapIcon } from "lucide-react";
import {
  BASEMAP_OPTIONS,
} from "@/components/map/basemapManager";
import type { BasemapMode } from "@/components/map/mapLayerRegistry";

interface BasemapSwitcherProps {
  mode: BasemapMode;
  onChange: (mode: BasemapMode) => void;
  offsetRight?: boolean;
}

const MODE_ICONS: Record<BasemapMode, typeof MapIcon> = {
  dark: MapIcon,
  satellite: Globe,
  "3d": Box,
};

export default function BasemapSwitcher({
  mode,
  onChange,
  offsetRight = false,
}: BasemapSwitcherProps) {
  const [isNarrowViewport, setIsNarrowViewport] = useState(false);

  useEffect(() => {
    const checkViewport = () => {
      setIsNarrowViewport(window.innerWidth < 768);
    };
    checkViewport();
    window.addEventListener("resize", checkViewport);
    return () => window.removeEventListener("resize", checkViewport);
  }, []);

  return (
    <div
      role="group"
      aria-label="Basemap visual mode"
      className={`pointer-events-auto absolute bottom-10 right-4 z-30 flex items-center gap-0.5 rounded border border-slate-800 bg-[#0B111A]/95 p-1 text-slate-300 shadow-xl transition-[right] duration-150 ${
        offsetRight ? "sm:right-[408px]" : ""
      }`}
    >
      {BASEMAP_OPTIONS.map((opt) => {
        const Icon = MODE_ICONS[opt.mode];
        const active = mode === opt.mode;
        const disabledOnMobile = isNarrowViewport && opt.mode === "3d";
        return (
          <button
            key={opt.mode}
            type="button"
            disabled={disabledOnMobile}
            aria-pressed={active}
            onClick={() => onChange(opt.mode)}
            title={
              disabledOnMobile
                ? "3D Morphology is simplified on narrow/touch viewports for performance"
                : opt.description
            }
            className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11px] font-medium transition-colors ${
              active
                ? "border border-emerald-500/40 bg-emerald-950/50 text-emerald-200"
                : disabledOnMobile
                  ? "cursor-not-allowed text-slate-600"
                  : "border border-transparent text-slate-400 hover:bg-slate-800/60 hover:text-slate-100"
            }`}
          >
            <Icon
              size={12}
              className={active ? "text-emerald-400" : "text-slate-500"}
            />
            <span>{opt.shortLabel}</span>
          </button>
        );
      })}
    </div>
  );
}
