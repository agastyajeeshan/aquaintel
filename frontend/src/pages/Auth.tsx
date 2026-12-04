import React, { useState } from "react";
import { useApp } from "../context/AppContext";
import { api, ENV } from "../services/api";
import {
  Waves,
  Lock,
  User,
} from "lucide-react";

export const Auth: React.FC = () => {
  const { currentUser, isAuthenticated, setCurrentUser, logoutSession, setActivePage, refreshData } = useApp();
  const [mode, setMode] = useState<"login" | "register" | "forgot">("login");
  const [username, setUsername] = useState<string>(ENV.hostedDemo ? "faculty" : "admin");
  const [password, setPassword] = useState<string>("");
  const [regFullName, setRegFullName] = useState<string>("");
  const [regUsername, setRegUsername] = useState<string>("");
  const [regEmail, setRegEmail] = useState<string>("");
  const [regPassword, setRegPassword] = useState<string>("");
  const [regRole, setRegRole] = useState<string>("OPERATOR");
  const [resetEmail, setResetEmail] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [msg, setMsg] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");

  const performRealLogin = async (u: string, p: string, fallbackRole: string, fallbackName: string) => {
    setErrorMsg("");
    setMsg("");
    try {
      setSubmitting(true);
      const res = await api.login(u, p);
      if (typeof window !== "undefined" && window.localStorage && res?.access_token) {
        localStorage.setItem(ENV.authTokenKey, res.access_token);
      }
      const me = await api.getCurrentUserProfile().catch(() => null);
      setCurrentUser({
        id: me?.id ?? 1,
        username: me?.username || res?.username || u,
        email: me?.email || `${res?.username || u}@aquaintel.io`,
        full_name: me?.full_name || res?.full_name || fallbackName,
        role: (me?.role || res?.role || fallbackRole) as any,
        phone: me?.phone,
        farm_id: me?.farm_id,
        is_platform_admin: Boolean(me?.is_platform_admin),
      } as any, true);
      setPassword("");
      await refreshData();
      setActivePage("dashboard");
    } catch (err: any) {
      const code = err?.status;
      if (code === 401) {
        setErrorMsg(err?.details?.detail || "Invalid username or password (HTTP 401).");
      } else if (code === 422) {
        setErrorMsg("Invalid login request format (HTTP 422).");
      } else if (code && code >= 500) {
        setErrorMsg(`Server authentication error (HTTP ${code}).`);
      } else {
        setErrorMsg(err?.details?.detail || err?.message || "Authentication failed. Verify backend connectivity.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) {
      setErrorMsg("Enter both username and password.");
      return;
    }
    await performRealLogin(
      username.trim(),
      password,
      "OPERATOR",
      username.trim()
    );
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg("");
    setMsg("");
    if (!regUsername.trim() || !regEmail.trim() || !regPassword) {
      setErrorMsg("Username, email, and password are required to register.");
      return;
    }
    try {
      setSubmitting(true);
      const res = await api.register({
        username: regUsername.trim(),
        email: regEmail.trim(),
        password: regPassword,
        full_name: regFullName.trim() || regUsername.trim(),
        role: regRole,
      });
      if (typeof window !== "undefined" && window.localStorage && res?.access_token) {
        localStorage.setItem(ENV.authTokenKey, res.access_token);
      }
      setCurrentUser({
        id: 1,
        username: res?.username || regUsername.trim(),
        email: regEmail.trim(),
        full_name: res?.full_name || regFullName.trim() || regUsername.trim(),
        role: (res?.role || regRole) as any,
      }, true);
      setRegPassword("");
      await refreshData();
      setActivePage("dashboard");
    } catch (err: any) {
      setErrorMsg(err?.details?.detail || err?.message || "Registration failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handlePasswordResetRequest = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg("");
    setMsg("");
    if (!resetEmail.trim()) {
      setErrorMsg("Enter your registered email address.");
      return;
    }
    try {
      setSubmitting(true);
      const res = await api.requestPasswordReset(resetEmail.trim());
      setMsg(res?.message || "Password reset instructions dispatched if email exists.");
    } catch (err: any) {
      setErrorMsg(err?.details?.detail || err?.message || "Password reset request failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSelectSeededProfile = (user: string, name: string) => {
    setMode("login");
    setUsername(user);
    setPassword("");
    setErrorMsg("");
    setMsg(`Selected seeded account '@${user}' (${name}). Enter password configured in seed_data.py and click Sign In.`);
  };

  return (
    <div className="min-h-screen bg-[#F6F8F6] flex flex-col justify-center py-12 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-md text-center">
        <div className="h-12 w-12 rounded-2xl bg-gradient-to-br from-[#247653] to-[#168B91] flex items-center justify-center text-white mx-auto shadow-soft">
          <Waves className="h-6 w-6" />
        </div>
        <h2 className="mt-4 text-2xl font-bold text-[#172820] tracking-tight">
          AQUA<span className="text-[#247653]">INTEL</span>
        </h2>
        <p className="mt-1 text-xs text-[#68776F]">
          Sense Smart. Predict Early. Farm Better.
        </p>
      </div>

      <div className="mt-6 sm:mx-auto sm:w-full sm:max-w-md px-4 sm:px-0">
        <div className="soft-card-elevated p-6 sm:p-8 space-y-5">
          {isAuthenticated && (
            <div className="p-3.5 rounded-xl bg-[#E3F3E9] border border-[#C6E7D2] text-xs space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-bold text-[#174D39]">Active JWT Session</span>
                <span className="px-2 py-0.5 rounded bg-white text-[#247653] font-mono font-bold text-[10px]">
                  {currentUser.role}
                </span>
              </div>
              <p className="text-[#172820]">
                Signed in as <strong>{currentUser.full_name}</strong> (@{currentUser.username})
              </p>
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setActivePage("dashboard")}
                  className="btn-primary text-xs py-1.5 px-3"
                >
                  Open Command Center
                </button>
                <button
                  type="button"
                  onClick={() => void logoutSession()}
                  className="btn-secondary text-xs py-1.5 px-3"
                >
                  Sign Out
                </button>
              </div>
            </div>
          )}

          {mode === "login" && (
            <form onSubmit={handleLogin} className="space-y-4 text-xs font-semibold text-[#172820]">
              <div className="pb-2 border-b border-[#E3EAE5]">
                <h3 className="text-base font-bold text-[#172820]">
                  {ENV.hostedDemo ? "Sign in to the Academic Demo" : "Sign in to Commercial Portal"}
                </h3>
                <p className="text-xs text-[#68776F] font-normal">{ENV.hostedDemo ? "Use your faculty demonstration credentials" : "Enter authorized operator credentials"}</p>
              </div>

              <div>
                <label htmlFor="sign-in-username" className="block mb-1 text-[#68776F]">Username / Operator ID</label>
                <div className="relative">
                  <User aria-hidden="true" className="pointer-events-none h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-[#68776F]" />
                  <input
                    id="sign-in-username"
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="soft-input soft-input--with-icon w-full text-xs"
                    required
                  />
                </div>
              </div>

              <div>
                <label htmlFor="sign-in-password" className="block mb-1 text-[#68776F]">Password</label>
                <div className="relative">
                  <Lock aria-hidden="true" className="pointer-events-none h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-[#68776F]" />
                  <input
                    id="sign-in-password"
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="soft-input soft-input--with-icon w-full text-xs"
                    required
                  />
                </div>
              </div>

              {!ENV.hostedDemo && <div className="flex items-center justify-between pt-1">
                <button
                  type="button"
                  onClick={() => setMode("forgot")}
                  className="text-[#247653] hover:underline font-semibold"
                >
                  Forgot Password?
                </button>
                <button
                  type="button"
                  onClick={() => setMode("register")}
                  className="text-[#68776F] hover:text-[#172820]"
                >
                  Create Account
                </button>
              </div>}

              <button
                type="submit"
                disabled={submitting}
                className="btn-primary w-full py-2.5 px-4 text-xs font-semibold mt-2 disabled:opacity-60"
              >
                {submitting ? "Signing In..." : "Sign In to AquaIntel"}
              </button>
            </form>
          )}

          {mode === "register" && (
            <form onSubmit={handleRegister} className="space-y-3.5 text-xs font-semibold text-[#172820]">
              <div className="pb-2 border-b border-[#E3EAE5]">
                <h3 className="text-base font-bold text-[#172820]">
                  Register Farm Operator
                </h3>
                <p className="text-xs text-[#68776F] font-normal">Provision a new farm-scoped operator or viewer account</p>
              </div>

              <div>
                <label className="block mb-1 text-[#68776F]">Full Name</label>
                <input
                  type="text"
                  value={regFullName}
                  onChange={(e) => setRegFullName(e.target.value)}
                  placeholder="e.g. Rajesh Reddy"
                  className="soft-input w-full text-xs"
                />
              </div>
              <div>
                <label className="block mb-1 text-[#68776F]">Username</label>
                <input
                  type="text"
                  value={regUsername}
                  onChange={(e) => setRegUsername(e.target.value)}
                  placeholder="rajesh"
                  className="soft-input w-full text-xs"
                  required
                />
              </div>
              <div>
                <label className="block mb-1 text-[#68776F]">Email</label>
                <input
                  type="email"
                  value={regEmail}
                  onChange={(e) => setRegEmail(e.target.value)}
                  placeholder="rajesh@aquaintel.io"
                  className="soft-input w-full text-xs"
                  required
                />
              </div>
              <div>
                <label className="block mb-1 text-[#68776F]">Role</label>
                <select
                  value={regRole}
                  onChange={(e) => setRegRole(e.target.value)}
                  className="soft-input w-full text-xs"
                >
                  <option value="OPERATOR">Operator</option>
                  <option value="FARM_MANAGER">Farm Manager</option>
                  <option value="VIEWER">Viewer</option>
                </select>
              </div>
              <div>
                <label className="block mb-1 text-[#68776F]">Password</label>
                <input
                  type="password"
                  value={regPassword}
                  onChange={(e) => setRegPassword(e.target.value)}
                  placeholder="Create password"
                  className="soft-input w-full text-xs"
                  required
                />
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="btn-primary w-full py-2.5 px-4 text-xs font-semibold disabled:opacity-60"
              >
                {submitting ? "Registering..." : "Register & Enter Portal"}
              </button>

              <button
                type="button"
                onClick={() => setMode("login")}
                className="w-full text-center text-[#247653] font-semibold"
              >
                Back to Sign In
              </button>
            </form>
          )}

          {mode === "forgot" && (
            <form onSubmit={handlePasswordResetRequest} className="space-y-4 text-xs font-semibold text-[#172820]">
              <div className="pb-2 border-b border-[#E3EAE5]">
                <h3 className="text-base font-bold text-[#172820]">
                  Password Recovery
                </h3>
                <p className="text-[#68776F] font-normal text-xs mt-0.5">
                  Enter your verified technician or manager email to request a reset token.
                </p>
              </div>
              <div>
                <label className="block mb-1 text-[#68776F]">Email Address</label>
                <input
                  type="email"
                  value={resetEmail}
                  onChange={(e) => setResetEmail(e.target.value)}
                  placeholder="operator@aquaintel.io"
                  className="soft-input w-full text-xs"
                  required
                />
              </div>
              <button
                type="submit"
                disabled={submitting}
                className="btn-primary w-full py-2.5 px-4 text-xs font-semibold disabled:opacity-60"
              >
                {submitting ? "Requesting..." : "Send Reset Request"}
              </button>
              <button
                type="button"
                onClick={() => setMode("login")}
                className="w-full text-center text-[#247653] font-semibold"
              >
                Cancel &amp; Return
              </button>
            </form>
          )}

          {errorMsg && (
            <div className="p-3 rounded-lg bg-[#FDF2F2] border border-[#F7C8C8] text-[#A32D2D] text-xs font-semibold">
              {errorMsg}
            </div>
          )}

          {msg && (
            <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-950 text-xs font-semibold">
              {msg}
            </div>
          )}

          {/* Seeded Role Selector (selects username without hardcoding credentials in client code) */}
          {!ENV.hostedDemo && <div className="pt-4 border-t border-[#E3EAE5] space-y-2">
            <span className="text-[10px] font-bold uppercase tracking-wider text-[#68776F] block text-center">
              Seeded Portal Accounts (Prefills Username)
            </span>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => handleSelectSeededProfile("admin", "Dr. K. Srinivas")}
                className="p-2.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] text-[#172820] hover:bg-[#EFF4F0] text-[11px] font-semibold text-left transition-all"
              >
                <span className="text-[#247653] font-bold block text-[10px]">ADMIN</span>
                @admin • Dr. K. Srinivas
              </button>

              <button
                type="button"
                onClick={() => handleSelectSeededProfile("manager", "V. Naresh")}
                className="p-2.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] text-[#172820] hover:bg-[#EFF4F0] text-[11px] font-semibold text-left transition-all"
              >
                <span className="text-[#168B91] font-bold block text-[10px]">MANAGER</span>
                @manager • V. Naresh
              </button>

              <button
                type="button"
                onClick={() => handleSelectSeededProfile("operator", "B. Venkat")}
                className="p-2.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] text-[#172820] hover:bg-[#EFF4F0] text-[11px] font-semibold text-left transition-all"
              >
                <span className="text-[#3478B8] font-bold block text-[10px]">OPERATOR</span>
                @operator • B. Venkat
              </button>

              <button
                type="button"
                onClick={() => handleSelectSeededProfile("viewer", "Rajiv Menon")}
                className="p-2.5 rounded-xl bg-[#F6F8F6] border border-[#E3EAE5] text-[#172820] hover:bg-[#EFF4F0] text-[11px] font-semibold text-left transition-all"
              >
                <span className="text-[#68776F] font-bold block text-[10px]">VIEWER</span>
                @viewer • Rajiv Menon
              </button>
            </div>
          </div>}
        </div>
      </div>
    </div>
  );
};
