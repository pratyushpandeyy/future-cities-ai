"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  fetchCurrentEnvironment,
  type LiveEnvironmentCurrentResponse,
} from "@/lib/api";

const NAV_ITEMS = [
  { href: "/", label: "Overview" },
  { href: "/explore", label: "Explore", aliases: ["/map"] },
  { href: "/neighbourhood", label: "Neighbourhood" },
  { href: "/compare", label: "Compare" },
  { href: "/insights", label: "Insights" },
] as const;

export default function TopNav() {
  const pathname = usePathname();
  const [liveEnv, setLiveEnv] = useState<LiveEnvironmentCurrentResponse | null>(null);
  const [envOffline, setEnvOffline] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchCurrentEnvironment({ neighbourhood: "Bengaluru" })
      .then((resp) => {
        if (!cancelled) {
          setLiveEnv(resp);
          setEnvOffline(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setEnvOffline(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const isActive = (href: string, aliases?: readonly string[]) => {
    if (href === "/") {
      return pathname === "/";
    }
    if (pathname.startsWith(href)) {
      return true;
    }
    return Boolean(aliases?.some((a) => pathname.startsWith(a)));
  };

  return (
    <header className="sticky top-0 z-50 h-14 w-full border-b border-slate-800/90 bg-[#0B111A]/95 backdrop-blur-sm">
      <div className="mx-auto flex h-full max-w-[1920px] items-center justify-between gap-4 px-4 sm:px-6">
        <div className="flex items-center gap-6">
          <Link href="/" className="flex items-center gap-2.5 text-slate-100">
            <span className="h-2 w-2 rounded-full bg-amber-400" aria-hidden="true" />
            <span className="text-sm font-semibold tracking-tight">
              Future Cities AI
            </span>
            <span className="hidden border-l border-slate-700 pl-2.5 text-xs font-medium text-slate-400 sm:inline">
              Bengaluru
            </span>
          </Link>

          <nav aria-label="Primary navigation" className="flex items-center gap-1 sm:gap-2">
            {NAV_ITEMS.map((item) => {
              const active = isActive(
                item.href,
                "aliases" in item ? item.aliases : undefined,
              );
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`relative flex h-14 items-center px-2.5 text-xs font-medium transition-colors sm:px-3 sm:text-[13px] ${
                    active
                      ? "text-slate-50"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {item.label}
                  {active ? (
                    <span
                      aria-hidden="true"
                      className="absolute inset-x-2 bottom-0 h-[2px] bg-slate-100"
                    />
                  ) : null}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="hidden items-center gap-4 text-xs text-slate-400 lg:flex">
          {liveEnv ? (
            <div className="flex items-center gap-3 font-mono tabular-nums">
              <span className="text-slate-500">Bengaluru Live</span>
              <span className="text-slate-200">
                {liveEnv.weather.temperature_2m_c !== null
                  ? `${liveEnv.weather.temperature_2m_c.toFixed(1)} °C`
                  : "— °C"}
              </span>
              <span className="text-slate-700">/</span>
              <span className="text-slate-300">
                US AQI{" "}
                {liveEnv.air_quality.us_aqi !== null
                  ? Math.round(liveEnv.air_quality.us_aqi)
                  : "—"}
              </span>
            </div>
          ) : envOffline ? (
            <span className="font-mono text-[11px] text-slate-500">
              Live feed offline
            </span>
          ) : (
            <span className="font-mono text-[11px] text-slate-600">
              Loading live feed...
            </span>
          )}
        </div>
      </div>
    </header>
  );
}
