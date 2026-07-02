import React from "react";
import { DASH } from "@/constants/testIds";
import { CheckCircle2, AlertTriangle, XCircle } from "lucide-react";

const STATUS_META = {
  connected: {
    label: "Connected",
    color: "#10B981",
    bg: "rgba(16,185,129,0.12)",
    Icon: CheckCircle2,
  },
  demo: {
    label: "Demo Mode",
    color: "#F59E0B",
    bg: "rgba(245,158,11,0.12)",
    Icon: AlertTriangle,
  },
  error: {
    label: "Error",
    color: "#EF4444",
    bg: "rgba(239,68,68,0.12)",
    Icon: XCircle,
  },
};

export default function SystemStatus({ services = [] }) {
  return (
    <section>
      <div className="flex items-baseline justify-between mb-3">
        <h2 className="font-heading tracking-tight text-base font-medium">
          System Status
        </h2>
        <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373]">
          {services.length} integration{services.length === 1 ? "" : "s"}
        </span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {services.map((s) => {
          const meta = STATUS_META[s.status] || STATUS_META.error;
          const { Icon } = meta;
          return (
            <div
              key={s.key}
              data-testid={DASH.statusCard(s.key)}
              className="border border-[#262626] hover:border-[#404040] bg-[#121212] rounded-sm p-4 transition-colors duration-200"
            >
              <div className="flex items-center justify-between mb-3">
                <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373]">
                  {s.label}
                </span>
                <span
                  className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-[0.12em] px-2 py-0.5 rounded-sm"
                  style={{ background: meta.bg, color: meta.color }}
                >
                  <Icon className="w-3 h-3" />
                  {meta.label}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <span
                  className="w-2 h-2 rounded-full"
                  style={{ background: meta.color, boxShadow: `0 0 0 4px ${meta.bg}` }}
                />
                <span className="text-sm">
                  {s.status === "connected" ? "🟢" : s.status === "demo" ? "🟡" : "🔴"}{" "}
                  {meta.label}
                </span>
              </div>
              <p className="text-xs text-[#A3A3A3] mt-2 leading-relaxed">{s.detail}</p>
            </div>
          );
        })}
      </div>
    </section>
  );
}
