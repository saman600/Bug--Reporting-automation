import React from "react";
import { DASH } from "@/constants/testIds";
import { Activity, CheckCircle2, Clock, Zap } from "lucide-react";

function Kpi({ label, value, sub, testid, Icon, accent = "#FAFAFA" }) {
  return (
    <div
      data-testid={testid}
      className="border border-[#262626] hover:border-[#404040] bg-[#121212] rounded-sm p-5 transition-colors duration-200"
    >
      <div className="flex items-center justify-between mb-4">
        <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373]">
          {label}
        </span>
        <Icon className="w-4 h-4" style={{ color: accent }} />
      </div>
      <div className="font-heading tracking-tight text-3xl font-semibold">
        {value}
      </div>
      {sub && <div className="text-xs text-[#A3A3A3] mt-2 font-mono">{sub}</div>}
    </div>
  );
}

export default function StatsGrid({ stats }) {
  const s = stats || {};
  return (
    <section>
      <h2 className="font-heading tracking-tight text-base font-medium mb-3">
        Automation Statistics
      </h2>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Kpi
          testid={DASH.statKpiTotal}
          label="Total Resolutions"
          value={s.total ?? "—"}
          sub={`${s.success ?? 0} successful · ${s.failed ?? 0} failed`}
          Icon={Activity}
        />
        <Kpi
          testid={DASH.statKpiSuccess}
          label="Success Rate"
          value={`${s.success_rate ?? 0}%`}
          sub="of all runs"
          Icon={CheckCircle2}
          accent="#10B981"
        />
        <Kpi
          testid={DASH.statKpiToday}
          label="Today"
          value={s.today ?? 0}
          sub="resolutions executed"
          Icon={Zap}
          accent="#F59E0B"
        />
        <Kpi
          testid={DASH.statKpiRunning}
          label="In-Flight"
          value={s.running ?? 0}
          sub="active runs"
          Icon={Clock}
        />
      </div>
    </section>
  );
}
