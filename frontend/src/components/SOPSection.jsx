import React from "react";
import { DASH } from "@/constants/testIds";
import { CheckCircle2, Clock } from "lucide-react";

export default function SOPSection({ sops }) {
  if (!sops) return null;
  return (
    <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
      <div className="border border-[#262626] bg-[#121212] rounded-sm p-5">
        <div className="flex items-center justify-between mb-4">
          <h3 className="font-heading tracking-tight text-base font-medium">
            Supported SOPs
          </h3>
          <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#10B981]">
            Active
          </span>
        </div>
        <div className="space-y-2">
          {(sops.supported || []).map((s) => (
            <div
              key={s.issue_type}
              data-testid={DASH.sopActive(s.issue_type)}
              className="flex items-center justify-between border border-[#262626] rounded-sm px-3 py-2.5 hover:border-[#10B981]/40 transition-colors duration-200"
            >
              <span className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-[#10B981]" />
                <span className="text-sm">{s.label}</span>
              </span>
              <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-[#737373]">
                {s.issue_type}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="border border-[#262626] bg-[#121212] rounded-sm p-5">
        <div className="flex items-center justify-between mb-4">
          <h3 className="font-heading tracking-tight text-base font-medium">
            Future SOPs
          </h3>
          <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#F59E0B]">
            Roadmap
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2">
          {(sops.future || []).map((s) => (
            <div
              key={s.key}
              data-testid={DASH.sopFuture(s.key)}
              className="border border-dashed border-[#262626] rounded-sm px-3 py-2.5 flex items-center gap-2 text-[#737373]"
            >
              <Clock className="w-3.5 h-3.5" />
              <span className="text-sm">{s.label}</span>
            </div>
          ))}
        </div>
        <p className="text-xs text-[#737373] mt-4 leading-relaxed font-mono">
          New SOPs plug into the ResolverEngine without modifying the Slack listener.
        </p>
      </div>
    </section>
  );
}
