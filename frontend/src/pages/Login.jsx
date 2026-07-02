import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import api, { auth } from "@/lib/api";
import { LOGIN } from "@/constants/testIds";
import { Boxes, Loader2, LogIn } from "lucide-react";

export default function Login() {
  const [email, setEmail] = useState("admin@opsflow.io");
  const [password, setPassword] = useState("opsflow123");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  
const onSubmit = async (e) => {
  e.preventDefault();

  console.log("onSubmit fired");

  setError("");
  setLoading(true);

  try {
    console.log("About to call API...");
    const { data } = await api.post("/admin/login", { email, password });
    console.log("API success", data);

    auth.setToken(data.access_token);
    auth.setUser(data.user);
    navigate("/", { replace: true });
  } catch (err) {
    console.error("LOGIN ERROR:", err);
    setError(err?.response?.data?.detail || err.message || "Login failed");
  } finally {
    setLoading(false);
  }
};

  return (
    <div className="min-h-screen bg-[#0A0A0A] text-[#FAFAFA] flex flex-col items-center justify-center px-6 font-sans">
      {/* Top brand */}
      <div className="absolute top-6 left-8 flex items-center gap-2">
        <Boxes className="w-5 h-5 text-[#FAFAFA]" />
        <span className="font-heading tracking-tight text-sm font-medium">
          OpsFlow Assistant
        </span>
      </div>

      <div className="w-full max-w-md">
        <div className="mb-10">
          <span className="inline-block text-[10px] tracking-[0.18em] uppercase text-[#737373] border border-[#262626] px-2 py-1 rounded-sm font-mono">
            Admin Console
          </span>
          <h1 className="font-heading tracking-tight text-3xl mt-4 font-semibold">
            Sign in to your control room.
          </h1>
          <p className="text-[#A3A3A3] text-sm mt-2 leading-relaxed">
            OpsFlow Assistant monitors your Slack #bug-reporting channel and
            auto-resolves logistics SOPs in seconds.
          </p>
        </div>

        <form
          onSubmit={onSubmit}
          className="border border-[#262626] bg-[#121212] p-6 rounded-sm space-y-5"
        >
          <div>
            <label className="block text-[11px] uppercase tracking-[0.12em] text-[#737373] mb-2 font-mono">
              Email
            </label>
            <input
              data-testid={LOGIN.emailInput}
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              className="w-full bg-[#0A0A0A] border border-[#262626] hover:border-[#404040] focus:border-[#FAFAFA] focus:outline-none rounded-sm px-3 py-2.5 text-sm font-mono transition-colors duration-200"
            />
          </div>
          <div>
            <label className="block text-[11px] uppercase tracking-[0.12em] text-[#737373] mb-2 font-mono">
              Password
            </label>
            <input
              data-testid={LOGIN.passwordInput}
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              className="w-full bg-[#0A0A0A] border border-[#262626] hover:border-[#404040] focus:border-[#FAFAFA] focus:outline-none rounded-sm px-3 py-2.5 text-sm font-mono transition-colors duration-200"
            />
          </div>

          {error && (
            <div
              data-testid={LOGIN.errorMsg}
              className="text-[#EF4444] text-xs border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 rounded-sm font-mono"
            >
              {error}
            </div>
          )}

          <button
            data-testid={LOGIN.submitBtn}
            disabled={loading}
            type="submit"
            className="w-full bg-[#FAFAFA] hover:bg-[#D4D4D4] disabled:opacity-50 text-[#0A0A0A] text-sm font-medium px-4 py-2.5 rounded-sm flex items-center justify-center gap-2 transition-colors duration-200"
          >
            {loading ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <LogIn className="w-4 h-4" />
            )}
            {loading ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <p className="text-[#737373] text-xs mt-6 font-mono">
          Default seeded credentials are pre-filled for the demo environment.
        </p>
      </div>
    </div>
  );
}
