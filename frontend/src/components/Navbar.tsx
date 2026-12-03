import React, { useState, useEffect } from "react";
import { useApp } from "../context/AppContext";
import { api } from "../services/api";
import {
  Waves,
  Wifi,
  WifiOff,
  Bell,
  SlidersHorizontal,
  FlaskConical,
  Database,
  AlertOctagon,
  RefreshCw,
  Menu,
} from "lucide-react";

export const Navbar: React.FC = () => {
  const {
    isDemoMode,
    setIsDemoMode,
    isOffline,
    setIsOffline,
    offlineQueueCount,
    activeAlertsCount,
    currentUser,
    setIsSimulateModalOpen,
    setActivePage,
    refreshData,
    operatingState,
    lastUpdated,
    dataSource,
    apiError,
    isMobileMenuOpen,
    setIsMobileMenuOpen,
  } = useApp();

  const [secondsAgo, setSecondsAgo] = useState<number>(0);

  useEffect(() => {
    const updateDiff = () => {
      if (lastUpdated) {
        const diff = Math.max(0, Math.floor((Date.now() - new Date(lastUpdated).getTime()) / 1000));
        setSecondsAgo(diff);
      }
    };
    updateDiff();
    const interval = setInterval(updateDiff, 1000);
    return () => clearInterval(interval);
  }, [lastUpdated]);

  const handleToggleOffline = async () => {
    const nextState = !isOffline;
    setIsOffline(nextState);
    try {
      await api.toggleOffline(nextState);
      refreshData();
    } catch (e) {
      console.warn("Failed to toggle offline on backend", e);
    }
  };

  const renderStateBadge = () => {
    switch (operatingState) {
      case "LIVE":
        return (
          <div
            title={`Core Backend Telemetry • Data Source: ${dataSource} (Physical Hardware Integration Deferred)`}
            className="hidden lg:inline-flex items-center space-x-1.5 px-2.5 py-1 rounded-lg bg-[#E3F3E9] border border-[#C6E7D2] text-[11px] font-bold text-[#247653] whitespace-nowrap shrink-0"
          >
            <span className="h-2 w-2 rounded-full bg-[#21845A] animate-pulse" />
            <span>CORE STREAM</span>
            <span className="text-[10px] text-[#247653]/70 font-medium tabular-nums">({secondsAgo}s)</span>
          </div>
        );
      case "DEMO":
        return (
          <div
            title={`Simulation Engine Active • Data Source: ${dataSource}`}
            className="hidden lg:inline-flex items-center space-x-1.5 px-2.5 py-1 rounded-lg bg-[#EFF4F0] border border-[#E3EAE5] text-[11px] font-bold text-[#174D39] whitespace-nowrap shrink-0"
          >
            <FlaskConical className="h-3.5 w-3.5 text-[#168B91]" />
            <span>SIMULATION</span>
            <span className="text-[10px] text-[#718078] font-medium tabular-nums">({secondsAgo}s)</span>
          </div>
        );
      case "OFFLINE":
        return (
          <div
            title={`Offline FIFO Spool Active • ${offlineQueueCount} packets queued`}
            className="hidden sm:inline-flex items-center space-x-1.5 px-2.5 py-1 rounded-lg bg-[#FEF7EC] border border-[#F6DFB3] text-[11px] font-bold text-[#B7791F] whitespace-nowrap shrink-0"
          >
            <WifiOff className="h-3.5 w-3.5 text-[#B7791F]" />
            <span>OFFLINE ({offlineQueueCount})</span>
          </div>
        );
      case "CACHED":
        return (
          <div
            title="Backend or WebSocket disconnected. Showing last known cached values."
            className="hidden lg:inline-flex items-center space-x-1.5 px-2.5 py-1 rounded-lg bg-[#F1F5F9] border border-[#CBD5E1] text-[11px] font-bold text-[#475569] whitespace-nowrap shrink-0"
          >
            <Database className="h-3.5 w-3.5 text-[#64748B]" />
            <span>CACHED</span>
            <span className="text-[10px] text-[#64748B] tabular-nums">({secondsAgo}s)</span>
          </div>
        );
      case "CONNECTING":
        return (
          <div className="hidden lg:inline-flex items-center space-x-1.5 px-2.5 py-1 rounded-lg bg-[#EFF6FB] border border-[#C3DCF1] text-[11px] font-bold text-[#3478B8] whitespace-nowrap shrink-0">
            <RefreshCw className="h-3.5 w-3.5 text-[#3478B8] animate-spin" />
            <span>CONNECTING</span>
          </div>
        );
      case "ERROR":
      default:
        return (
          <div
            title={apiError || "API communication failure"}
            className="hidden sm:inline-flex items-center space-x-1.5 px-2.5 py-1 rounded-lg bg-[#FDF2F2] border border-[#F7C8C8] text-[11px] font-bold text-[#C84040] whitespace-nowrap shrink-0"
          >
            <AlertOctagon className="h-3.5 w-3.5 text-[#C84040]" />
            <span>LINK ERROR</span>
          </div>
        );
    }
  };

  return (
    <header className="h-16 shrink-0 w-full bg-white border-b border-[#E3EAE5] z-30 shadow-[0_1px_4px_rgba(23,40,32,0.03)]">
      <div className="h-full w-full px-3 sm:px-5 lg:px-6 flex items-center justify-between gap-2 min-w-0">
        {/* Left: Branding & Farm Identity */}
        <div className="flex items-center gap-2.5 sm:gap-3 min-w-0">
          <button
            onClick={() => setIsMobileMenuOpen(!isMobileMenuOpen)}
            className="lg:hidden p-2 rounded-xl text-[#1C2922] hover:bg-[#EFF4F0] border border-[#E3EAE5] transition-colors shrink-0"
            aria-label="Toggle navigation drawer"
          >
            <Menu className="h-5 w-5 text-[#247653]" />
          </button>

          <button
            type="button"
            onClick={() => setActivePage("dashboard")}
            className="flex items-center gap-2.5 min-w-0 text-left focus:outline-none group"
          >
            <div className="h-9 w-9 rounded-xl bg-[#247653] flex items-center justify-center text-white shadow-[0_2px_8px_rgba(36,118,83,0.2)] shrink-0 group-hover:bg-[#174D39] transition-colors">
              <Waves className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-base sm:text-lg font-extrabold tracking-tight text-[#1C2922] whitespace-nowrap">
                  AQUA<span className="text-[#168B91]">INTEL</span>
                </span>
                <span className="hidden lg:inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-bold bg-[#E3F3E9] text-[#247653] border border-[#C6E7D2] whitespace-nowrap">
                  10-HA COMMERCIAL
                </span>
              </div>
              <p className="hidden xl:block text-[11px] text-[#718078] font-medium leading-none mt-0.5 truncate">
                Autonomous Prawn Farm &amp; Predictive Intelligence • Nellore, AP
              </p>
            </div>
          </button>
        </div>

        {/* Right: Controls, Telemetry Indicator & User Profile */}
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          {/* Operating State Badge */}
          {renderStateBadge()}

          {/* Real vs Demo Toggle */}
          <div className="hidden md:flex items-center bg-[#EFF4F0] rounded-xl p-0.5 border border-[#E3EAE5] text-xs font-semibold shrink-0">
            <button
              onClick={() => setIsDemoMode(false)}
              title="Switch to Real Physical Hardware Mode"
              className={`px-2.5 py-1 rounded-lg transition-all text-[11px] whitespace-nowrap ${
                !isDemoMode
                  ? "bg-white text-[#1C2922] shadow-[0_1px_3px_rgba(30,60,45,0.06)] font-bold"
                  : "text-[#718078] hover:text-[#1C2922]"
              }`}
            >
              REAL DATA
            </button>
            <button
              onClick={() => setIsDemoMode(true)}
              title="Switch to Deterministic Coastal Aquaculture Simulator"
              className={`px-2.5 py-1 rounded-lg transition-all text-[11px] whitespace-nowrap ${
                isDemoMode
                  ? "bg-[#247653] text-white shadow-[0_1px_4px_rgba(36,118,83,0.25)] font-bold"
                  : "text-[#718078] hover:text-[#1C2922]"
              }`}
            >
              DEMO MODE
            </button>
          </div>

          {/* Offline Mode Toggle & Queue Badge */}
          <button
            onClick={handleToggleOffline}
            title={
              isOffline
                ? `Offline Mode Active (${offlineQueueCount} packets queued locally)`
                : "Online Mode Active (Live Telemetry)"
            }
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-semibold border transition-all whitespace-nowrap shrink-0 ${
              isOffline
                ? "bg-[#FEF7EC] text-[#B7791F] border-[#F6DFB3]"
                : "bg-white text-[#718078] border-[#E3EAE5] hover:bg-[#EFF4F0] hover:text-[#1C2922]"
            }`}
          >
            {isOffline ? (
              <>
                <WifiOff className="h-3.5 w-3.5 text-[#B7791F] shrink-0" />
                <span className="hidden sm:inline">OFFLINE</span>
                <span className="px-1.5 py-0.2 bg-[#F6DFB3] text-[#B7791F] rounded-full text-[10px] font-bold tabular-nums">
                  {offlineQueueCount}
                </span>
              </>
            ) : (
              <>
                <Wifi className="h-3.5 w-3.5 text-[#21845A] shrink-0" />
                <span className="hidden sm:inline text-[#21845A]">ONLINE</span>
              </>
            )}
          </button>

          {/* Simulate Event Button */}
          <button
            onClick={() => setIsSimulateModalOpen(true)}
            title="Simulate Aquaculture Event"
            aria-label="Simulate Event"
            className="flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-xl text-xs font-semibold bg-[#EFF4F0] text-[#1C2922] border border-[#E3EAE5] hover:bg-[#E3F3E9] hover:text-[#247653] hover:border-[#C6E7D2] transition-colors whitespace-nowrap shrink-0"
          >
            <SlidersHorizontal className="h-3.5 w-3.5 text-[#168B91] shrink-0" />
            <span className="hidden sm:inline">Simulate Event</span>
          </button>

          {/* Alerts Bell */}
          <button
            onClick={() => setActivePage("alerts")}
            className="relative p-2 rounded-xl text-[#718078] hover:bg-[#EFF4F0] hover:text-[#1C2922] transition-colors border border-transparent hover:border-[#E3EAE5] shrink-0"
            title="Alert Center"
            aria-label="Alert Center"
          >
            <Bell className="h-4 w-4" />
            {activeAlertsCount > 0 && (
              <span className="absolute top-0.5 right-0.5 h-4 min-w-[16px] px-1 bg-[#C84040] text-white text-[10px] font-bold rounded-full flex items-center justify-center shadow-sm tabular-nums">
                {activeAlertsCount}
              </span>
            )}
          </button>

          {/* User Profile Pill (Opens Login / Profile Switcher) */}
          <button
            type="button"
            onClick={() => setActivePage("auth")}
            title={`${currentUser.full_name} • ${currentUser.role.replace("_", " ")} (Click to Sign In / Switch Operator)`}
            className="flex items-center gap-2 pl-2 border-l border-[#E3EAE5] shrink-0 cursor-pointer hover:opacity-85 transition-opacity text-left"
          >
            <div className="h-8 w-8 rounded-full bg-[#E3F3E9] border border-[#C6E7D2] flex items-center justify-center font-bold text-xs text-[#247653] shrink-0">
              {currentUser.full_name?.charAt(0) || "U"}
            </div>
            <div className="hidden xl:block text-left">
              <p className="text-xs font-bold text-[#1C2922] leading-tight whitespace-nowrap">
                {currentUser.full_name}
              </p>
              <span className="text-[10px] font-semibold text-[#247653] uppercase tracking-wider block whitespace-nowrap">
                {currentUser.role.replace("_", " ")}
              </span>
            </div>
          </button>
        </div>
      </div>
    </header>
  );
};
