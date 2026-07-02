import React, { useState } from "react";
import { DASH } from "@/constants/testIds";
import api, { API, auth } from "@/lib/api";
import {
  Hash,
  Send,
  CheckCircle2,
  XCircle,
  Loader2,
  Bot,
  Play,
  RotateCcw,
} from "lucide-react";

const SUGGESTIONS = [
  "AWB: GS1782763693 — Shipment delivered but stuck in OFD.",
  "Delivered but showing OFD for AWB GS9981726354",
  "RTO unfreeze required for AWB BZ2245119807",
  "Wrongly delivered — please mark undelivered. AWB: BZN67512983",
];

function StepIcon({ status }) {
  if (status === "success")
    return <CheckCircle2 className="w-4 h-4 text-[#10B981]" />;
  if (status === "failed") return <XCircle className="w-4 h-4 text-[#EF4444]" />;
  if (status === "running")
    return <Loader2 className="w-4 h-4 text-[#F59E0B] animate-spin" />;
  return (
    <span className="w-4 h-4 rounded-full border border-[#3a3d42] inline-block" />
  );
}

function SlackBubble({ author, time, isBot, children }) {
  return (
    <div className="flex gap-3 py-2">
      <div
        className={`w-9 h-9 shrink-0 rounded-md flex items-center justify-center font-mono text-xs ${
          isBot
            ? "bg-[#4A154B] text-white"
            : "bg-[#1264A3] text-white"
        }`}
      >
        {isBot ? <Bot className="w-4 h-4" /> : author?.[0]?.toUpperCase() || "U"}
      </div>
      <div className="flex-1">
        <div className="flex items-baseline gap-2 mb-1">
          <span className="text-[#E8E8E8] font-medium text-sm">{author}</span>
          {isBot && (
            <span className="bg-[#3a3d42] text-[10px] text-[#D1D2D3] font-mono uppercase tracking-[0.08em] px-1.5 py-0.5 rounded-sm">
              APP
            </span>
          )}
          <span className="text-[#8F8F8F] text-xs font-mono">{time}</span>
        </div>
        <div className="text-[#D1D2D3] text-sm leading-relaxed">{children}</div>
      </div>
    </div>
  );
}

export default function SlackMockPanel() {
  const [text, setText] = useState(SUGGESTIONS[0]);
  const [stage, setStage] = useState("idle"); // idle | detected | running | done
  const [resolution, setResolution] = useState(null);
  const [error, setError] = useState("");

  const now = () =>
    new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  const reset = () => {
    setStage("idle");
    setResolution(null);
    setError("");
  };

  const runStream = async () => {
    setError("");
    if (!text.trim()) return;
    setStage("detected");
    // detect first
    try {
      const { data } = await api.post("/demo/detect", { text });
      if (!data.matched) {
        setError(
          "No supported issue detected. Try one of the example messages below."
        );
        setStage("idle");
        return;
      }
      // start streaming
      setStage("running");
      setResolution({
        awb: data.awb,
        issue_label: data.issue_label,
        status: "running",
        steps: [],
      });

      const token = auth.getToken();
      const res = await fetch(`${API}/demo/simulate/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ text, user_name: "ops.user" }),
      });

      if (!res.ok || !res.body) {
        const err = await res.text();
        setError(`Stream failed: ${err}`);
        setStage("idle");
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n\n");
        buf = lines.pop() || "";
        for (const line of lines) {
          if (line.startsWith("event: end")) {
            setStage("done");
            continue;
          }
          if (line.startsWith("data: ")) {
            try {
              const obj = JSON.parse(line.slice(6));
              setResolution((prev) => ({ ...prev, ...obj }));
              if (obj.final || obj.status === "success" || obj.status === "failed") {
                setStage("done");
              }
            } catch {
              // ignore parse errors
            }
          }
        }
      }
      setStage((s) => (s === "running" ? "done" : s));
    } catch (e) {
      setError(e?.message || "Simulation failed");
      setStage("idle");
    }
  };

  const steps = resolution?.steps || [];

  return (
    <section data-testid={DASH.slackPanel}>
      <div className="flex items-baseline justify-between mb-3">
        <h2 className="font-heading tracking-tight text-base font-medium">
          Live Slack Simulation
        </h2>
        <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373]">
          dashboard preview only
        </span>
      </div>

      {/* Input bar */}
      <div className="border border-[#262626] bg-[#121212] rounded-sm p-4 mb-4">
        <label className="block text-[10px] uppercase tracking-[0.18em] text-[#737373] mb-2 font-mono">
          Simulate a #bug-reporting message
        </label>
        <div className="flex flex-col md:flex-row gap-3">
          <input
            data-testid={DASH.simulateInput}
            type="text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="AWB: GS1782763693 — Shipment delivered but stuck in OFD."
            className="flex-1 bg-[#0A0A0A] border border-[#262626] focus:border-[#FAFAFA] focus:outline-none rounded-sm px-3 py-2.5 text-sm font-mono transition-colors"
          />
          <div className="flex gap-2">
            <button
              data-testid={DASH.simulateRunBtn}
              disabled={stage === "running" || stage === "detected"}
              onClick={runStream}
              className="bg-[#FAFAFA] hover:bg-[#D4D4D4] disabled:opacity-50 text-[#0A0A0A] text-xs font-medium px-4 py-2.5 rounded-sm flex items-center gap-2 transition-colors uppercase tracking-[0.05em]"
            >
              {stage === "running" ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Play className="w-3.5 h-3.5" />
              )}
              Simulate
            </button>
            <button
              data-testid={DASH.simulateReset}
              onClick={reset}
              className="border border-[#262626] hover:border-[#404040] bg-transparent text-[#A3A3A3] hover:text-[#FAFAFA] text-xs px-3 py-2.5 rounded-sm flex items-center gap-2 transition-colors uppercase tracking-[0.05em]"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Reset
            </button>
          </div>
        </div>
        <div className="flex flex-wrap gap-2 mt-3">
          {SUGGESTIONS.map((s, i) => (
            <button
              key={i}
              onClick={() => setText(s)}
              className="text-[10px] font-mono uppercase tracking-[0.08em] border border-[#262626] hover:border-[#404040] text-[#A3A3A3] px-2 py-1 rounded-sm transition-colors"
            >
              ex {i + 1}
            </button>
          ))}
        </div>
        {error && (
          <div className="mt-3 text-[#EF4444] text-xs border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 rounded-sm font-mono">
            {error}
          </div>
        )}
      </div>

      {/* Slack-styled panel */}
      <div className="rounded-sm overflow-hidden border border-[#262626]">
        {/* header */}
        <div className="bg-[#222529] px-4 py-2.5 border-b border-[#1A1D21] flex items-center gap-2">
          <Hash className="w-4 h-4 text-[#ABABAD]" />
          <span className="text-[#E8E8E8] text-sm font-medium">bug-reporting</span>
          <span className="text-[#8F8F8F] text-xs ml-2 font-mono">
            preview · sandbox
          </span>
        </div>
        {/* body */}
        <div className="bg-[#1A1D21] px-4 py-3 min-h-[260px] space-y-1">
          {stage === "idle" && (
            <SlackBubble author="OpsFlow Assistant" time={now()} isBot>
              <span className="text-[#8F8F8F]">
                Waiting for a bug report in this channel…
              </span>
            </SlackBubble>
          )}

          {(stage === "detected" || stage === "running" || stage === "done") && (
            <SlackBubble author="ops.user" time={now()}>
              {text}
            </SlackBubble>
          )}

          {(stage === "detected" || stage === "running" || stage === "done") && (
            <SlackBubble author="OpsFlow Assistant" time={now()} isBot>
              <div className="border-l-4 border-[#10B981] pl-3">
                <div className="font-medium text-[#E8E8E8] mb-1">
                  🤖  Issue Detected
                </div>
                <div className="text-sm">
                  <span className="font-medium">
                    {resolution?.issue_label || "Delivered but Stuck in OFD"}
                  </span>
                  <span className="text-[#8F8F8F]"> · Shipment </span>
                  <code className="bg-[#222529] text-[#E8E8E8] px-1.5 py-0.5 rounded-sm text-xs font-mono">
                    {resolution?.awb || "—"}
                  </code>
                </div>
                <div className="text-[#8F8F8F] text-xs mt-2">
                  This issue can be resolved automatically.
                </div>
                {stage === "detected" && (
                  <div className="flex gap-2 mt-3">
                    <button className="bg-[#007A5A] hover:bg-[#148567] text-white text-xs font-medium px-3 py-1.5 rounded-sm">
                      ✅ Resolve
                    </button>
                    <button className="bg-transparent border border-[#3a3d42] hover:bg-[#222529] text-[#E8E8E8] text-xs font-medium px-3 py-1.5 rounded-sm">
                      ❌ Cancel
                    </button>
                  </div>
                )}
              </div>
            </SlackBubble>
          )}

          {(stage === "running" || stage === "done") && (
            <SlackBubble author="OpsFlow Assistant" time={now()} isBot>
              <div className="border border-[#3a3d42] rounded-sm p-3 bg-[#222529]/40">
                <div className="text-[#E8E8E8] font-medium text-sm mb-3">
                  OpsFlow Resolver — live
                </div>
                <ol className="space-y-2.5">
                  {steps.length === 0 && (
                    <li className="text-[#8F8F8F] text-xs italic">Initialising…</li>
                  )}
                  {steps.map((st, idx) => (
                    <li
                      key={idx}
                      data-testid={DASH.slackStep(idx)}
                      className="flex items-start gap-2.5"
                    >
                      <span className="mt-0.5">
                        <StepIcon status={st.status} />
                      </span>
                      <div className="flex-1">
                        <div className="text-[#E8E8E8] text-sm">
                          <span className="font-mono text-[10px] text-[#8F8F8F] mr-2">
                            STEP {idx + 1}
                          </span>
                          {st.name}
                        </div>
                        {st.detail && (
                          <div className="text-[#ABABAD] text-xs mt-1 font-mono">
                            {st.detail}
                          </div>
                        )}
                      </div>
                    </li>
                  ))}
                </ol>
              </div>
            </SlackBubble>
          )}

          {stage === "done" && (
            <SlackBubble author="OpsFlow Assistant" time={now()} isBot>
              <div
                data-testid={DASH.reportBlock}
                className="border border-[#10B981]/40 bg-[#10B981]/5 rounded-sm p-4"
              >
                <div className="flex items-center gap-2 mb-3">
                  <span className="text-lg">
                    {resolution?.status === "success" ? "✅" : "❌"}
                  </span>
                  <span className="font-heading text-[#E8E8E8] tracking-tight text-base font-medium">
                    Resolution Report
                  </span>
                </div>
                <pre className="text-[#D1D2D3] text-xs font-mono whitespace-pre-wrap leading-relaxed">
                  {resolution?.report_text || ""}
                </pre>
              </div>
            </SlackBubble>
          )}
        </div>
        {/* footer composer */}
        <div className="bg-[#1A1D21] border-t border-[#222529] px-4 py-3 flex items-center gap-2">
          <div className="flex-1 border border-[#3a3d42] rounded-sm px-3 py-2 text-[#8F8F8F] text-xs font-mono">
            Message #bug-reporting
          </div>
          <Send className="w-4 h-4 text-[#8F8F8F]" />
        </div>
      </div>
    </section>
  );
}
