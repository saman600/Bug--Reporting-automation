import React, { useEffect, useState, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import api, { auth } from "@/lib/api";
import { DASH } from "@/constants/testIds";
import SystemStatus from "@/components/SystemStatus";
import StatsGrid from "@/components/StatsGrid";
import RecentResolutions from "@/components/RecentResolutions";
import SOPSection from "@/components/SOPSection";
import SlackMockPanel from "@/components/SlackMockPanel";
import ResolutionDetailDialog from "@/components/ResolutionDetailDialog";
import { Boxes, LogOut, RefreshCcw } from "lucide-react";

export default function Dashboard() {
  const navigate = useNavigate();
  const user = auth.getUser();

  const [system, setSystem] = useState({ services: [], demo_mode: true });
  const [stats, setStats] = useState({});
  const [recent, setRecent] = useState([]);
  const [sops, setSops] = useState({ supported: [], future: [] });
  const [detail, setDetail] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadAll = useCallback(async () => {
    setRefreshing(true);
    try {
      const [sys, st, rec, sop] = await Promise.all([
        api.get("/admin/system-status"),
        api.get("/admin/stats"),
        api.get("/admin/resolutions?limit=20"),
        api.get("/admin/sops"),
      ]);
      setSystem(sys.data);
      setStats(st.data);
      setRecent(rec.data);
      setSops(sop.data);
    } catch (e) {
      console.error(e);
    } finally {
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
    const t = setInterval(loadAll, 12000);
    return () => clearInterval(t);
  }, [loadAll]);

  const logout = () => {
    auth.clear();
    navigate("/login", { replace: true });
  };

  return (
    <div
      data-testid={DASH.root}
      className="min-h-screen bg-[#0A0A0A] text-[#FAFAFA] font-sans"
    >
      {/* Header */}
      <header className="sticky top-0 z-30 backdrop-blur-xl bg-[#0A0A0A]/80 border-b border-[#262626]">
        <div className="max-w-7xl mx-auto px-6 md:px-8 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-3" data-testid={DASH.brand}>
            <Boxes className="w-5 h-5" />
            <div>
              <div className="font-heading tracking-tight text-sm font-semibold leading-none">
                OpsFlow Assistant
              </div>
              <div className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373] mt-1">
                Admin Console · v1.0
              </div>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={loadAll}
              className="border border-[#262626] hover:border-[#404040] text-[#A3A3A3] hover:text-[#FAFAFA] text-xs px-3 py-1.5 rounded-sm flex items-center gap-1.5 transition-colors uppercase tracking-[0.05em]"
            >
              <RefreshCcw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
              Refresh
            </button>
            <div className="text-xs text-[#A3A3A3] font-mono hidden md:block">
              {user?.email}
            </div>
            <button
              data-testid={DASH.logoutBtn}
              onClick={logout}
              className="border border-[#262626] hover:border-[#EF4444]/40 hover:text-[#EF4444] text-[#A3A3A3] text-xs px-3 py-1.5 rounded-sm flex items-center gap-1.5 transition-colors uppercase tracking-[0.05em]"
            >
              <LogOut className="w-3.5 h-3.5" />
              Logout
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 md:px-8 py-8 space-y-10">
        {/* Hero / Page intro */}
        <section className="flex items-end justify-between gap-6 flex-wrap">
          <div>
            <span className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373] border border-[#262626] px-2 py-1 rounded-sm">
              Slack-first automation
            </span>
            <h1 className="font-heading tracking-tight text-3xl sm:text-4xl mt-4 font-semibold leading-tight">
              The Operations team never leaves Slack.
              <br />
              <span className="text-[#737373]">You watch from here.</span>
            </h1>
            <p className="text-[#A3A3A3] text-sm mt-3 max-w-2xl leading-relaxed">
              OpsFlow Assistant continuously monitors{" "}
              <code className="font-mono bg-[#121212] border border-[#262626] px-1.5 py-0.5 rounded-sm text-[#FAFAFA] text-xs">
                #bug-reporting
              </code>
              , detects supported operational issues, and resolves them
              end-to-end with a single Slack button click.
            </p>
          </div>
          {system.demo_mode && (
            <div className="border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-3 py-2 rounded-sm">
              <div className="text-[10px] font-mono uppercase tracking-[0.18em] text-[#F59E0B]">
                Demo Mode Active
              </div>
              <div className="text-xs text-[#FAFAFA] mt-1 max-w-[260px]">
                Slack &amp; integration creds not configured. The dashboard runs
                a faithful preview of the production flow.
              </div>
            </div>
          )}
        </section>

        <SystemStatus services={system.services} />

        <StatsGrid stats={stats} />

        <SlackMockPanel />

        <SOPSection sops={sops} />

        <RecentResolutions items={recent} onView={setDetail} />

        <footer className="pt-6 border-t border-[#262626] flex items-center justify-between text-[10px] font-mono uppercase tracking-[0.18em] text-[#737373]">
          <span>Issue resolution never happens from this dashboard — only from Slack.</span>
          <span>OpsFlow · {new Date().getFullYear()}</span>
        </footer>
      </main>

      {detail && (
        <ResolutionDetailDialog
          resolution={detail}
          onClose={() => setDetail(null)}
        />
      )}
    </div>
  );
}
