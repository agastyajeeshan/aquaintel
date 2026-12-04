import React, { createContext, useContext, useState, useEffect } from "react";
import type { User, FarmOverview, PondSummary } from "../types";
import { api, ENV } from "../services/api";

export type WsConnectionStatus = "DISCONNECTED" | "CONNECTING" | "CONNECTED" | "RECONNECTING" | "FAILED";
export type OperatingState = "LIVE" | "DEMO" | "OFFLINE" | "CACHED" | "CONNECTING" | "ERROR";

export type PageId =
  | "dashboard"
  | "ponds"
  | "pond-detail"
  | "water-quality"
  | "feeding"
  | "aeration"
  | "disease"
  | "cv"
  | "devices"
  | "alerts"
  | "analytics"
  | "roi"
  | "farm-mgmt"
  | "maintenance"
  | "reports"
  | "settings"
  | "climate"
  | "autonomous"
  | "edge-cloud"
  | "mlops"
  | "auth";


export interface AutonomousStatusSummary {
  operating_mode: string;
  mode_description?: string;
  cloud_connected?: boolean;
  local_edge_failsafe_active?: boolean;
  last_mode_change_at?: string | null;
  changed_by_user?: string | null;
}

interface AppContextType {
  activePage: PageId;
  setActivePage: (page: PageId) => void;
  canGoBack: boolean;
  goBack: () => void;
  selectedPondId: number;
  isDemoMode: boolean;
  setIsDemoMode: (val: boolean) => void;
  isOffline: boolean;
  setIsOffline: (val: boolean) => void;
  offlineQueueCount: number;
  setOfflineQueueCount: (val: number) => void;
  wsStatus: WsConnectionStatus;
  operatingState: OperatingState;
  lastUpdated: Date | null;
  dataSource: string;
  gatewayStatus: string;
  apiError: string | null;
  apiStatusCode: number | null;
  isHardwareConnected: boolean;
  isAuthenticated: boolean;
  currentUser: User;
  setCurrentUser: (user: User, authenticated?: boolean) => void;
  logoutSession: () => Promise<void>;
  overview: FarmOverview | null;
  ponds: PondSummary[];
  autonomousStatus: AutonomousStatusSummary | null;
  activeAlertsCount: number;
  isSimulateModalOpen: boolean;
  setIsSimulateModalOpen: (open: boolean) => void;
  isMobileMenuOpen: boolean;
  setIsMobileMenuOpen: (open: boolean) => void;
  refreshData: () => Promise<void>;
  navigateToPondDetail: (pondId: number) => void;
}

const demoViewerUser: User = {
  id: 9999,
  username: "demo_user",
  email: "demo@aquaintel.io",
  full_name: "Demo Sandbox Session",
  role: "DEMO_VIEWER" as any,
  phone: "",
};

const AppContext = createContext<AppContextType | undefined>(undefined);

type PageLocation = { page: PageId; pondId: number };

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [pageHistory, setPageHistory] = useState<PageLocation[]>(() => [{
    page: ENV.hostedDemo && !localStorage.getItem(ENV.authTokenKey) ? "auth" : "dashboard",
    pondId: 1,
  }]);
  const { page: activePage, pondId: selectedPondId } = pageHistory[pageHistory.length - 1];
  const canGoBack = pageHistory.length > 1;

  const navigate = (page: PageId, pondId?: number) => {
    setPageHistory((history) => {
      const current = history[history.length - 1];
      const next = { page, pondId: pondId ?? current.pondId };
      if (current.page === next.page && current.pondId === next.pondId) return history;
      const previous = current.page === "auth" ? history.slice(0, -1) : history;
      const last = previous[previous.length - 1];
      return last?.page === next.page && last.pondId === next.pondId ? previous : [...previous, next];
    });
  };

  const setActivePage = (page: PageId) => navigate(page);
  const goBack = () => setPageHistory((history) => history.length > 1 ? history.slice(0, -1) : history);
  const [isDemoMode, setIsDemoMode] = useState<boolean>(true);
  const [isOffline, setIsOffline] = useState<boolean>(false);
  const [offlineQueueCount, setOfflineQueueCount] = useState<number>(0);
  const [wsStatus, setWsStatus] = useState<WsConnectionStatus>("CONNECTING");
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [apiStatusCode, setApiStatusCode] = useState<number | null>(null);
  const [gatewayStatus, setGatewayStatus] = useState<string>("UNKNOWN");
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(false);
  const [currentUser, setCurrentUserState] = useState<User>(demoViewerUser);
  const [overview, setOverview] = useState<FarmOverview | null>(null);
  const [ponds, setPonds] = useState<PondSummary[]>([]);
  const [autonomousStatus, setAutonomousStatus] = useState<AutonomousStatusSummary | null>(null);
  const [activeAlertsCount, setActiveAlertsCount] = useState<number>(0);
  const [isSimulateModalOpen, setIsSimulateModalOpen] = useState<boolean>(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState<boolean>(false);

  // AquaIntel is currently software-first; physical hardware integration is explicitly deferred.
  // Physical sensors and contactor relays are not physically deployed in this software phase.
  const isHardwareConnected = false;

  const setCurrentUser = (user: User, authenticated?: boolean) => {
    setCurrentUserState(user);
    const nextAuth =
      authenticated !== undefined
        ? authenticated
        : Boolean(
            typeof window !== "undefined" &&
              window.localStorage?.getItem(ENV.authTokenKey) &&
              user.role !== ("DEMO_VIEWER" as any)
          );
    setIsAuthenticated(nextAuth);
    setIsDemoMode(ENV.hostedDemo || !nextAuth);
  };

  const logoutSession = async () => {
    try {
      if (typeof window !== "undefined" && window.localStorage?.getItem(ENV.authTokenKey)) {
        await api.logout();
      }
    } catch {
      // Clear local session regardless of server logout response
    } finally {
      if (typeof window !== "undefined" && window.localStorage) {
        window.localStorage.removeItem(ENV.authTokenKey);
      }
      setIsAuthenticated(false);
      setIsDemoMode(true);
      setCurrentUserState(demoViewerUser);
      if (ENV.hostedDemo) setPageHistory([{ page: "auth", pondId: 1 }]);
      await refreshData();
    }
  };

  const operatingState: OperatingState = (() => {
    if (apiError) return "ERROR";
    if (isOffline) return "OFFLINE";
    if (wsStatus === "CONNECTING" && !overview) return "CONNECTING";
    if (wsStatus === "FAILED" || wsStatus === "DISCONNECTED") return overview ? "CACHED" : "ERROR";
    if (isDemoMode) return "DEMO";
    return "LIVE";
  })();

  const dataSource = (() => {
    if (apiError) return "Backend Telemetry Unavailable (Awaiting Reconnect)";
    if (isDemoMode) return "Simulated Demo Backend (Software-Only • Hardware Deferred)";
    if (isOffline) return "Local Gateway Flash Buffer (Offline FIFO Spool)";
    if (wsStatus === "FAILED" || wsStatus === "DISCONNECTED") return "HTTP Polling / Cached Snapshots (WebSocket Reconnecting)";
    return "AquaIntel Core Backend (Persisted Database • Hardware Deferred)";
  })();

  useEffect(() => {
    const hydrateAuth = async () => {
      if (typeof window === "undefined" || !window.localStorage) return;
      const token = window.localStorage.getItem(ENV.authTokenKey);
      if (!token) {
        setIsAuthenticated(false);
        setIsDemoMode(true);
        setCurrentUserState(demoViewerUser);
        return;
      }
      try {
        const me = await api.getCurrentUserProfile();
        if (me && me.username && me.role !== "DEMO_VIEWER") {
          setCurrentUserState({
            id: me.id ?? 1,
            username: me.username,
            email: me.email || `${me.username}@aquaintel.io`,
            full_name: me.full_name || me.username,
            role: me.role,
            phone: me.phone,
            farm_id: me.farm_id,
            is_platform_admin: Boolean(me.is_platform_admin),
          } as any);
          setIsAuthenticated(true);
          setIsDemoMode(ENV.hostedDemo);
        } else {
          window.localStorage.removeItem(ENV.authTokenKey);
          setIsAuthenticated(false);
          setIsDemoMode(true);
          setCurrentUserState(demoViewerUser);
        }
      } catch (e: any) {
        if (e?.status === 401 || e?.status === 403) {
          window.localStorage.removeItem(ENV.authTokenKey);
          setIsAuthenticated(false);
          setIsDemoMode(true);
          setCurrentUserState(demoViewerUser);
        }
      }
    };
    void hydrateAuth();
  }, []);

  const refreshData = async () => {
    try {
      const [ovData, pData] = await Promise.all([
        api.getFarmOverview(),
        api.getPonds(),
      ]);
      setOverview(ovData);
      setPonds(Array.isArray(pData) ? pData : []);
      setLastUpdated(new Date());
      setApiError(null);
      setApiStatusCode(null);
      if (ovData?.connectivity?.lora_gateway) {
        setGatewayStatus(ovData.connectivity.lora_gateway);
      } else {
        setGatewayStatus(ovData?.connectivity?.internet || "ONLINE");
      }
      if (ovData?.active_alerts_count !== undefined) {
        setActiveAlertsCount(ovData.active_alerts_count);
      }
      try {
        const autoRes = await api.getAutonomousStatus();
        if (autoRes && typeof autoRes === "object") {
          setAutonomousStatus(autoRes);
        }
      } catch {
        // Keep prior known autonomous status if supplementary call temporarily fails
      }
    } catch (e: any) {
      console.warn("Could not refresh live data from backend:", e);
      const code = typeof e?.status === "number" ? e.status : null;
      setApiStatusCode(code);
      if (code === 401) {
        setApiError("Authentication required (HTTP 401)");
      } else if (code === 403) {
        setApiError("Access denied for current farm/session (HTTP 403)");
      } else if (code === 404) {
        setApiError("Requested telemetry endpoint not found (HTTP 404)");
      } else if (code !== null && code >= 500) {
        setApiError(`Backend or proxy error (HTTP ${code})`);
      } else {
        setApiError(e?.message || "Backend service unreachable");
      }
      setGatewayStatus("DISCONNECTED");
    }
  };

  useEffect(() => {
    refreshData();
    const interval = setInterval(refreshData, 5000);
    return () => clearInterval(interval);
  }, []);

  // WebSocket Live Telemetry Connection with Exponential Backoff
  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimeout: any = null;
    let retryCount = 0;
    let isUnmounted = false;

    const connectWs = () => {
      if (isUnmounted) return;

      const wsUrl = ENV.getWsBaseUrl();
      setWsStatus(retryCount === 0 ? "CONNECTING" : "RECONNECTING");

      try {
        ws = new WebSocket(wsUrl);

        ws.onopen = () => {
          if (isUnmounted) return;
          console.log(`Telemetry WebSocket connected: ${wsUrl}`);
          setWsStatus("CONNECTED");
          retryCount = 0;
        };

        ws.onmessage = (event) => {
          if (isUnmounted) return;
          try {
            const data = JSON.parse(event.data);
            if (data.type === "TELEMETRY_UPDATE") {
              setLastUpdated(new Date());
              if (data.is_offline !== undefined) {
                setIsOffline(data.is_offline);
                setOfflineQueueCount(data.offline_queue_count || 0);
              }
              // Update ponds live without page reload!
              if (Array.isArray(data.ponds) && data.ponds.length > 0) {
                setPonds((prev) => {
                  if (prev.length === 0) return prev;
                  return prev.map((p) => {
                    const update = data.ponds.find((up: any) => up.pond_id === p.id);
                    if (!update) return p;
                    return {
                      ...p,
                      status: update.status,
                      active_event: update.active_event,
                      water_quality: {
                        ...(p.water_quality ?? {}),
                        do: update.metrics?.do?.value ?? p.water_quality?.do,
                        ph: update.metrics?.ph?.value ?? p.water_quality?.ph,
                        temperature: update.metrics?.temperature?.value ?? p.water_quality?.temperature,
                        ammonia: update.metrics?.ammonia?.value ?? p.water_quality?.ammonia,
                        salinity: update.metrics?.salinity?.value ?? p.water_quality?.salinity,
                        turbidity: update.metrics?.turbidity?.value ?? p.water_quality?.turbidity,
                      },
                    };
                  });
                });
              }
            }
          } catch (err) {
            console.error("WS parse error", err);
          }
        };

        ws.onerror = () => {
          if (isUnmounted) return;
          setWsStatus(retryCount > 8 ? "FAILED" : "RECONNECTING");
        };

        ws.onclose = () => {
          if (isUnmounted) return;
          setWsStatus(retryCount > 8 ? "FAILED" : "DISCONNECTED");
          // Exponential backoff: 1s, 1.5s, 2.25s, ... capped at 30s + jitter
          const delay = Math.min(30000, 1000 * Math.pow(1.5, retryCount)) + Math.random() * 500;
          retryCount++;
          reconnectTimeout = setTimeout(connectWs, delay);
        };
      } catch (err) {
        if (isUnmounted) return;
        setWsStatus("FAILED");
        const delay = Math.min(30000, 2000 * Math.pow(1.5, retryCount));
        retryCount++;
        reconnectTimeout = setTimeout(connectWs, delay);
      }
    };

    connectWs();

    return () => {
      isUnmounted = true;
      if (ws) {
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
      }
      if (reconnectTimeout) clearTimeout(reconnectTimeout);
      setWsStatus("DISCONNECTED");
    };
  }, []);

  const navigateToPondDetail = (pondId: number) => navigate("pond-detail", pondId);

  return (
    <AppContext.Provider
      value={{
        activePage,
        setActivePage,
        canGoBack,
        goBack,
        selectedPondId,
        isDemoMode,
        setIsDemoMode,
        isOffline,
        setIsOffline,
        offlineQueueCount,
        setOfflineQueueCount,
        wsStatus,
        operatingState,
        lastUpdated,
        dataSource,
        gatewayStatus,
        apiError,
        apiStatusCode,
        isHardwareConnected,
        isAuthenticated,
        currentUser,
        setCurrentUser,
        logoutSession,
        overview,
        ponds,
        autonomousStatus,
        activeAlertsCount,
        isSimulateModalOpen,
        setIsSimulateModalOpen,
        isMobileMenuOpen,
        setIsMobileMenuOpen,
        refreshData,
        navigateToPondDetail,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export const useApp = () => {
  const context = useContext(AppContext);
  if (!context) throw new Error("useApp must be used within AppProvider");
  return context;
};
