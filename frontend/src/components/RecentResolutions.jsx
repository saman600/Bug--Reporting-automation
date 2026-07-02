import React from "react";
import { DASH } from "@/constants/testIds";

function StatusPill({ status }) {
  const map = {
    success: { c: "#10B981", bg: "rgba(16,185,129,0.12)", l: "SUCCESS" },
    failed: { c: "#EF4444", bg: "rgba(239,68,68,0.12)", l: "FAILED" },
    running: { c: "#F59E0B", bg: "rgba(245,158,11,0.12)", l: "RUNNING" },
    pending: { c: "#A3A3A3", bg: "rgba(163,163,163,0.10)", l: "PENDING" },
    cancelled: { c: "#737373", bg: "rgba(115,115,115,0.10)", l: "CANCELLED" },
  };
  const m = map[status] || map.pending;
  return (
    <span
      className="text-[10px] font-mono uppercase tracking-[0.12em] px-2 py-0.5 rounded-sm"
      style={{ background: m.bg, color: m.c }}
    >
      {m.l}
    </span>
  );
}

function relTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const sec = Math.max(1, Math.round((Date.now() - d.getTime()) / 1000));
  if (sec < 60) return `${sec}s ago`;
  if (sec < 3600) return `${Math.round(sec / 60)}m ago`;
  if (sec < 86400) return `${Math.round(sec / 3600)}h ago`;
  return d.toLocaleDateString();
}

export default function RecentResolutions({ items = [], onView }) {
  return (
    <section>
      <div className="flex items-baseline justify-between mb-3">
        <h2 className="font-heading tracking-tight text-base font-medium">
          Recent Resolutions
        </h2>
        <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373]">
          {items.length} runs
        </span>
      </div>
      <div className="border border-[#262626] bg-[#121212] rounded-sm overflow-hidden">
        <table
          data-testid={DASH.recentTable}
          className="w-full text-sm"
        >
          <thead>
            <tr className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#737373] border-b border-[#262626]">
              <th className="text-left px-4 py-2.5 font-normal">AWB</th>
              <th className="text-left px-4 py-2.5 font-normal">Issue</th>
              <th className="text-left px-4 py-2.5 font-normal">Source</th>
              <th className="text-left px-4 py-2.5 font-normal">Triggered By</th>
              <th className="text-left px-4 py-2.5 font-normal">Status</th>
              <th className="text-right px-4 py-2.5 font-normal">When</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-12 text-center text-[#737373] text-xs">
                  No resolutions yet. Run a simulation to see one here.
                </td>
              </tr>
            )}
            {items.map((r) => (
              <tr
                key={r.id}
                data-testid={DASH.recentRow(r.id)}
                onClick={() => onView && onView(r)}
                className="border-b border-[#262626] last:border-0 hover:bg-[#1A1A1A] cursor-pointer transition-colors duration-150"
              >
                <td className="px-4 py-3 font-mono text-xs">{r.awb}</td>
                <td className="px-4 py-3 text-[#A3A3A3]">{r.issue_label}</td>
                <td className="px-4 py-3 text-[#A3A3A3] text-xs">
                  <span className="font-mono uppercase tracking-[0.1em] text-[10px] text-[#737373]">
                    {r.source}
                  </span>
                </td>
                <td className="px-4 py-3 text-[#A3A3A3] text-xs">{r.triggered_by || "—"}</td>
                <td className="px-4 py-3">
                  <StatusPill status={r.status} />
                </td>
                <td className="px-4 py-3 text-right text-[#737373] text-xs font-mono">
                  {relTime(r.created_at)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
