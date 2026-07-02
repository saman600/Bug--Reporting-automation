import React from "react";
import { DASH } from "@/constants/testIds";
import { X, CheckCircle2, XCircle, Loader2 } from "lucide-react";

function IconFor({ status }) {
  if (status === "success") return <CheckCircle2 className="w-4 h-4 text-[#10B981]" />;
  if (status === "failed") return <XCircle className="w-4 h-4 text-[#EF4444]" />;
  if (status === "running") return <Loader2 className="w-4 h-4 text-[#F59E0B] animate-spin" />;
  return <span className="w-3 h-3 rounded-full border border-[#404040] inline-block" />;
}

export default function ResolutionDetailDialog({ resolution, onClose }) {
  if (!resolution) return null;
  return (
    <div
      className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center px-4"
      onClick={onClose}
    >
      <div
        data-testid={DASH.detailDialog}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-2xl bg-[#0A0A0A] border border-[#262626] rounded-sm max-h-[85vh] overflow-y-auto"
      >
        <div className="sticky top-0 bg-[#0A0A0A] border-b border-[#262626] px-6 py-4 flex items-center justify-between">
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373]">
              Resolution detail
            </div>
            <div className="font-heading tracking-tight text-lg font-medium mt-1">
              {resolution.issue_label}{" "}
              <code className="font-mono text-sm text-[#A3A3A3] ml-2">
                {resolution.awb}
              </code>
            </div>
          </div>
          <button
            onClick={onClose}
            className="border border-[#262626] hover:border-[#404040] rounded-sm p-1.5"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="px-6 py-5 space-y-5">
          <div className="grid grid-cols-2 gap-4 text-sm">
            <Field label="Status" value={resolution.status?.toUpperCase()} />
            <Field label="Source" value={resolution.source} />
            <Field label="Triggered By" value={resolution.triggered_by || "—"} />
            <Field
              label="Channel"
              value={resolution.slack_channel_name || "—"}
            />
            <Field label="Started" value={resolution.created_at} mono />
            <Field
              label="Completed"
              value={resolution.completed_at || "—"}
              mono
            />
          </div>

          <div>
            <h4 className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373] mb-2">
              Workflow
            </h4>
            <ol className="border border-[#262626] rounded-sm divide-y divide-[#262626]">
              {(resolution.steps || []).map((s, i) => (
                <li
                  key={i}
                  className="px-4 py-3 flex items-start gap-3"
                >
                  <span className="mt-0.5">
                    <IconFor status={s.status} />
                  </span>
                  <div className="flex-1">
                    <div className="text-sm">
                      <span className="font-mono text-[10px] text-[#737373] mr-2">
                        STEP {i + 1}
                      </span>
                      {s.name}
                    </div>
                    {s.detail && (
                      <div className="text-xs text-[#A3A3A3] mt-1 font-mono">
                        {s.detail}
                      </div>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          </div>

          {resolution.update_tracking_payload && (
            <div>
              <h4 className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373] mb-2">
                Tracking Update Payload
              </h4>
              <pre className="bg-[#121212] border border-[#262626] rounded-sm p-3 text-xs font-mono text-[#A3A3A3] overflow-x-auto">
                {JSON.stringify(resolution.update_tracking_payload, null, 2)}
              </pre>
            </div>
          )}

          {resolution.report_text && (
            <div>
              <h4 className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373] mb-2">
                Report
              </h4>
              <pre className="bg-[#121212] border border-[#262626] rounded-sm p-3 text-xs font-mono text-[#D4D4D4] whitespace-pre-wrap">
                {resolution.report_text}
              </pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Field({ label, value, mono }) {
  return (
    <div>
      <div className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373] mb-1">
        {label}
      </div>
      <div className={`text-sm ${mono ? "font-mono" : ""}`}>{value || "—"}</div>
    </div>
  );
}
