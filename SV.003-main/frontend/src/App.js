import React, {
  useState,
  useEffect,
  useRef,
  useCallback,
  lazy,
  Suspense,
} from "react";
import {
  BarChart3,
  Brain,
  Calculator,
  CalendarDays,
  ChartNoAxesColumn,
  CircleHelp,
  ClipboardList,
  Cloud,
  CloudRain,
  CloudSun,
  Crown,
  FlaskConical,
  Gem,
  Lock,
  Microscope,
  Moon,
  Package,
  PawPrint,
  Plus,
  Receipt,
  Search,
  Settings,
  Shield,
  Stethoscope,
  Sun,
  Thermometer,
  User,
} from "lucide-react";
import { SpeedInsights } from "@vercel/speed-insights/react";
import { useNavigate, useLocation, useSearchParams } from "react-router-dom";
import { isPetOwnerProfile } from "./lib/ownerApi";
import "./App.css";
import "./Custom.css";
import "./ThemeEnhancements.css";
import "./darkModeOverrides.css";
import "./styles/premiumMotion.css";
import "./styles/clinicMobileFixes.css";
import "./styles/clinicPolish.css";
import "./styles/consultationFlow.css";
import "./components/clinical/consultationFormDataView.css";
import "./components/consultation/clinicalAnalysisView.css";
import "./PlatformOnboarding.css";
import "./styles/dashboardDarkMode.css";
import "./styles/dashboardPolish.css";
import {
  createConsultationSupabase,
  listConsultationsSupabase,
  updateConsultationPayloadSupabase,
  uploadMedicalImageSupabase,
} from "./lib/supabaseApi";
import { BACKEND_URL, getBackendUrl } from "./lib/backendUrl";
import { friendlyFetchError, friendlyDatabaseError, formatApiErrorDetail } from "./lib/friendlyFetchError";
import { normalizePetSex } from "./lib/petSex";
import { hydrateFormDataFromChart } from "./lib/clinicalChartSync";
import { fetchPatient } from "./lib/clinicApi";
import { preloadAppNamespaces } from "./lib/loadI18nNamespace";
import { finalizeCedulaFlowEntry } from "./lib/cedulaFlowAuth";
import { loadCedulaFlow, saveCedulaFlow } from "./lib/cedulaFlowStorage";
import { fetchWithTimeout, fetchJsonWithRetry } from "./lib/fetchWithTimeout";
import { getAuthHeaders, persistAuthFromResponse } from "./lib/authHeaders";
import { downloadConsultationPdf, cleanClinicalDisplayText } from "./lib/consultationPdf";
import { applyDocumentTheme, readStoredTheme } from "./lib/themeSync";
import {
  markNewUserDiagnosticoRedirect,
  consumeNewUserDiagnosticoRedirect,
} from "./lib/guiaaOnboarding";
import { notifyError, notifySuccess, notifyQuotaError } from "./lib/appToast";
import { getPasswordValidationError, PASSWORD_RULES_ATTR, normalizePasswordInput } from "./lib/passwordPolicy";
import { useTranslation } from "react-i18next";
import { PasswordRequirementsHint } from "./components/PasswordRequirementsHint";
import {
  trackMetaLead,
  trackMetaCompleteRegistration,
  trackMetaInitiateCheckout,
} from "./lib/metaPixel";
import { trackProductEvent } from "./lib/productAnalytics";
import { missingEssentialConsultationFields } from "./lib/consultationEssentials";
import { LATAM_COUNTRIES, countryLabel } from "./lib/latamCountries";
import { shouldShowTrialSurvey } from "./lib/trialSurvey";
import { TrialSurveyModal } from "./components/TrialSurveyModal";
import { SupportChatWidget } from "./components/SupportChatWidget";
import { PlumitasVoiceGuide } from "./components/voice/PlumitasVoiceGuide";
import { dispatchOpenHelp } from "./lib/supportReadState";
import { VetProvider, useVet } from "./context/VetContext";
import { LoadingScreen } from "./components/LoadingScreen";
import { LazySpeciesForm } from "./components/forms/LazySpeciesForm";
import { PrivacyModal } from "./components/PrivacyModal";
import { TermsAndConditionsModal } from "./components/TermsAndConditionsModal";
import { LandingScreenshotCapturePage } from "./pages/LandingScreenshotCapturePage";
import { DashboardActivitySection } from "./components/dashboard/DashboardActivitySection";
import {
  DEFAULT_PACKAGES,
  DEFAULT_CREDIT_PACKAGES,
  getMembershipQuota,
  getPlanDisplayName,
  parseMembershipCatalogResponse,
} from "./lib/membershipPlans";
import {
  canAccessFeature,
  MEMBERSHIP_FEATURES,
  canCreateConsultation,
  isTrialExhausted,
  isMembershipExpired,
  getTrialExhaustedMessage,
  isAwaitingFirstTrialConsultation,
} from "./lib/membershipAccess";
import { MembershipFeatureGate } from "./components/MembershipFeatureGate";
import { InviteRegisterPage } from "./pages/InviteRegisterPage";
import { Header } from "./components/Header";
import { AppShell } from "./layout/AppShell";
import { AuthPageShell } from "./layout/AuthPageShell";
import { SignIn } from "./components/auth/SignIn";
import { ClinicShell } from "./layout/ClinicShell";
import { ClinicProvider } from "./context/ClinicContext";
import { AppointmentRequestPortal } from "./pages/clinic/AppointmentRequestPortal";
import { PatientSelector } from "./components/clinic/PatientSelector";
import { PatientAntecedents } from "./components/clinic/PatientAntecedents";
import { ModuleHelpTip } from "./components/clinic/ModuleHelpTip";
import { Button } from "./components/ui/button";
import { StarRating } from "./components/ui/star-rating";
import { ClinicalAnalysisView } from "./components/consultation/ClinicalAnalysisView";
import { Card } from "./components/ui/card";
import { Input } from "./components/ui/input";
import { Label } from "./components/ui/label";
import { Checkbox } from "./components/ui/checkbox";
import { Textarea } from "./components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "./components/ui/select";
import { Toaster } from "./components/ui/sonner";

const isPremiumMember = (vet) =>
  canAccessFeature(vet, MEMBERSHIP_FEATURES.expertMode);

const VIEW_TO_PATH = {
  dashboard: "/app/dashboard",
  clients: "/app/clientes",
  patients: "/app/clientes",
  agenda: "/app/agenda",
  inventory: "/app/inventario",
  billing: "/app/facturacion",
  reports: "/app/reportes",
  tools: "/app/herramientas",
  settings: "/app/configuracion",
  admin: "/app/admin",
  "new-consultation": "/app/consultas/nueva",
  "consultation-history": "/app/historial",
  "medical-images": "/app/imagenes",
  membership: "/app/membresia",
  profile: "/app/perfil",
  help: "/app/ayuda",
  "payment-success": "/payment-success",
};

const PATH_TO_VIEW = {
  ...Object.fromEntries(
    Object.entries(VIEW_TO_PATH)
      .filter(([view]) => view !== "patients")
      .map(([view, path]) => [path, view]),
  ),
  "/app/pacientes": "clients",
};

const AUTH_REDIRECT_KEY = "guiaa_auth_redirect";
const CHECKOUT_SESSION_KEY = "guiaa_checkout_session_id";

function storeCheckoutSessionId(sessionId) {
  const value = (sessionId || "").trim();
  if (!value) return;
  try {
    sessionStorage.setItem(CHECKOUT_SESSION_KEY, value);
  } catch {
    /* ignore */
  }
}

function readCheckoutSessionId() {
  try {
    return sessionStorage.getItem(CHECKOUT_SESSION_KEY) || "";
  } catch {
    return "";
  }
}

function isProtectedAppPath(pathname) {
  return pathname === "/app" || pathname.startsWith("/app/");
}

function isOwnerConsultaPath(pathname) {
  return pathname === "/consulta" || pathname.startsWith("/consulta/");
}

function isPatientChartPath(pathname) {
  return /^\/app\/pacientes\/[^/]+$/.test(pathname || "");
}

function isAppointmentRequestPath(pathname) {
  return /^\/solicitar-cita\/[^/]+/.test(pathname || "");
}

function isKnownRoutePath(pathname) {
  if (!pathname) return false;
  if (
    pathname === "/" ||
    pathname === "/login" ||
    pathname === "/registro" ||
    pathname === "/recursos" ||
    pathname === "/payment-success" ||
    pathname === "/captura-landing"
  ) {
    return true;
  }
  if (PATH_TO_VIEW[pathname]) return true;
  if (isPatientChartPath(pathname)) return true;
  if (isOwnerConsultaPath(pathname)) return true;
  if (isAppointmentRequestPath(pathname)) return true;
  if (pathname === "/app" || pathname === "/app/") return true;
  return false;
}

function readAuthRedirect() {
  try {
    const stored = sessionStorage.getItem(AUTH_REDIRECT_KEY);
    if (!stored) return null;
    if (PATH_TO_VIEW[stored] || isPatientChartPath(stored)) return stored;
    return null;
  } catch {
    return null;
  }
}

function storeAuthRedirect(pathname) {
  if (!isProtectedAppPath(pathname)) return;
  try {
    sessionStorage.setItem(AUTH_REDIRECT_KEY, pathname);
  } catch {
    /* ignore */
  }
}

function consumeAuthRedirect() {
  const path = readAuthRedirect();
  if (!path) return null;
  try {
    sessionStorage.removeItem(AUTH_REDIRECT_KEY);
  } catch {
    /* ignore */
  }
  return path;
}


const LandingPage = lazy(() =>
  import("./pages/LandingPage").then((m) => ({ default: m.LandingPage })),
);
const LandingResourcesPage = lazy(() =>
  import("./pages/landing/LandingResourcesPage").then((m) => ({
    default: m.LandingResourcesPage,
  })),
);
const NotFoundPage = lazy(() =>
  import("./pages/NotFoundPage").then((m) => ({ default: m.NotFoundPage })),
);
const ClinicDashboardPage = lazy(() =>
  import("./pages/clinic/ClinicDashboardPage").then((m) => ({ default: m.ClinicDashboardPage })),
);
const ClientsPatientsPage = lazy(() =>
  import("./pages/clinic/ClientsPatientsPage").then((m) => ({ default: m.ClientsPatientsPage })),
);
const PatientClinicalChartPage = lazy(() =>
  import("./pages/clinic/PatientClinicalChartPage"),
);
const AgendaPage = lazy(() =>
  import("./pages/clinic/AgendaPage").then((m) => ({ default: m.AgendaPage })),
);
const InventoryPage = lazy(() =>
  import("./pages/clinic/InventoryPage").then((m) => ({ default: m.InventoryPage })),
);
const BillingPage = lazy(() =>
  import("./pages/clinic/BillingPage").then((m) => ({ default: m.BillingPage })),
);
const ReportsPage = lazy(() =>
  import("./pages/clinic/ReportsPage").then((m) => ({ default: m.ReportsPage })),
);
const SettingsPage = lazy(() =>
  import("./pages/clinic/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);
const ToolsPage = lazy(() =>
  import("./pages/clinic/ToolsPage").then((m) => ({ default: m.ToolsPage })),
);
const AdminPage = lazy(() =>
  import("./pages/clinic/AdminPage").then((m) => ({ default: m.AdminPage })),
);
const MembershipPage = lazy(() =>
  import("./pages/MembershipPage").then((m) => ({ default: m.MembershipPage })),
);
const MembershipAccessDeniedPage = lazy(() =>
  import("./pages/MembershipAccessDeniedPage").then((m) => ({
    default: m.MembershipAccessDeniedPage,
  })),
);
const PaymentSuccessPage = lazy(() =>
  import("./pages/PaymentSuccessPage").then((m) => ({ default: m.PaymentSuccessPage })),
);
const OwnerApp = lazy(() =>
  import("./pages/owner/OwnerApp").then((m) => ({ default: m.OwnerApp })),
);
const ProfilePage = lazy(() =>
  import("./pages/ProfilePage").then((m) => ({ default: m.ProfilePage })),
);
const ConsultationHistoryPage = lazy(() =>
  import("./pages/ConsultationHistoryPage").then((m) => ({ default: m.ConsultationHistoryPage })),
);
const MedicalImagesPage = lazy(() =>
  import("./pages/MedicalImagesPage").then((m) => ({ default: m.MedicalImagesPage })),
);
const HelpCenterPage = lazy(() =>
  import("./pages/clinic/HelpCenterPage").then((m) => ({ default: m.HelpCenterPage })),
);
const CommandPalette = ({ isOpen, onClose, setView, openExpertConsultation, veterinarian }) => {
  const { t } = useTranslation("clinic");
  const { platformAdmin } = useVet();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef(null);

  const commands = [
    {
      id: "dashboard",
      title: t("commandPalette.dashboardTitle"),
      description: t("commandPalette.dashboardDesc"),
      icon: BarChart3,
      shortcut: "",
      action: () => setView("dashboard"),
    },
    {
      id: "clients",
      title: t("commandPalette.clientsTitle"),
      description: t("commandPalette.clientsDesc"),
      icon: PawPrint,
      shortcut: "",
      action: () => setView("clients"),
    },
    {
      id: "agenda",
      title: t("commandPalette.agendaTitle"),
      description: t("commandPalette.agendaDesc"),
      icon: CalendarDays,
      shortcut: "",
      action: () => setView("agenda"),
    },
    {
      id: "inventory",
      title: t("commandPalette.inventoryTitle"),
      description: t("commandPalette.inventoryDesc"),
      icon: Package,
      shortcut: "",
      feature: MEMBERSHIP_FEATURES.inventory,
      action: () => setView("inventory"),
    },
    {
      id: "billing",
      title: t("commandPalette.billingTitle"),
      description: t("commandPalette.billingDesc"),
      icon: Receipt,
      shortcut: "",
      feature: MEMBERSHIP_FEATURES.billing,
      action: () => setView("billing"),
    },
    {
      id: "reports",
      title: t("commandPalette.reportsTitle"),
      description: t("commandPalette.reportsDesc"),
      icon: ChartNoAxesColumn,
      shortcut: "",
      feature: MEMBERSHIP_FEATURES.reports,
      action: () => setView("reports"),
    },
    {
      id: "tools",
      title: t("commandPalette.toolsTitle"),
      description: t("commandPalette.toolsDesc"),
      icon: Calculator,
      shortcut: "",
      action: () => setView("tools"),
    },
    {
      id: "settings",
      title: t("commandPalette.settingsTitle"),
      description: t("commandPalette.settingsDesc"),
      icon: Settings,
      shortcut: "",
      action: () => setView("settings"),
    },
    {
      id: "help",
      title: t("commandPalette.helpTitle"),
      description: t("commandPalette.helpDesc"),
      icon: CircleHelp,
      shortcut: "",
      action: () => dispatchOpenHelp(),
    },
    {
      id: "new-consultation",
      title: t("commandPalette.diagnosisTitle"),
      description: t("commandPalette.diagnosisDesc"),
      icon: Stethoscope,
      shortcut: "N",
      action: () => setView("new-consultation"),
    },
    {
      id: "consultation-history",
      title: t("commandPalette.historyTitle"),
      description: t("commandPalette.historyDesc"),
      icon: ClipboardList,
      shortcut: "H",
      action: () => setView("consultation-history"),
    },
    {
      id: "medical-images",
      title: t("commandPalette.labTitle"),
      description: t("commandPalette.labDesc"),
      icon: FlaskConical,
      shortcut: "",
      feature: MEMBERSHIP_FEATURES.medicalImages,
      action: () => setView("medical-images"),
    },
    {
      id: "membership",
      title: t("commandPalette.membershipTitle"),
      description: t("commandPalette.membershipDesc"),
      icon: Crown,
      shortcut: "M",
      action: () => setView("membership"),
    },
    {
      id: "profile",
      title: t("commandPalette.profileTitle"),
      description: t("commandPalette.profileDesc"),
      icon: User,
      shortcut: "P",
      action: () => setView("profile"),
    },
  ];

  if (platformAdmin) {
    commands.splice(9, 0, {
      id: "admin",
      title: t("commandPalette.adminTitle"),
      description: t("commandPalette.adminDesc"),
      icon: Shield,
      shortcut: "",
      action: () => setView("admin"),
    });
  }

  if (isPremiumMember(veterinarian)) {
    const consultIdx = commands.findIndex((c) => c.id === "new-consultation");
    const insertAt = consultIdx >= 0 ? consultIdx + 1 : commands.length;
    commands.splice(insertAt, 0, {
      id: "expert-consultation",
      title: t("commandPalette.expertTitle"),
      description: t("commandPalette.expertDesc"),
      icon: Brain,
      shortcut: "E",
      action: () => openExpertConsultation?.(),
    });
  }

  const accessibleCommands = commands.filter((cmd) => {
    if (!cmd.feature) return true;
    return canAccessFeature(veterinarian, cmd.feature, { platformAdmin });
  });

  const filteredCommands = accessibleCommands.filter(
    (cmd) =>
      cmd.title.toLowerCase().includes(query.toLowerCase()) ||
      cmd.description.toLowerCase().includes(query.toLowerCase()),
  );

  useEffect(() => {
    if (isOpen && inputRef.current) {
      inputRef.current.focus();
    }
  }, [isOpen]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (!isOpen) return;

      if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIndex((prev) =>
          prev < filteredCommands.length - 1 ? prev + 1 : 0,
        );
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIndex((prev) =>
          prev > 0 ? prev - 1 : filteredCommands.length - 1,
        );
      } else if (e.key === "Enter" && filteredCommands[activeIndex]) {
        e.preventDefault();
        filteredCommands[activeIndex].action();
        onClose();
      } else if (e.key === "Escape") {
        onClose();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, activeIndex, filteredCommands, onClose]);

  if (!isOpen) return null;

  return (
    <div
      className="command-palette-overlay"
      onClick={onClose}
      role="presentation"
    >
      <div
        className="command-palette"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={t("commandPalette.dialogLabel")}
      >
        <div className="command-palette-input-wrapper">
          <Search
            className="command-palette-search-icon"
            size={18}
            strokeWidth={2}
            aria-hidden
          />
          <input
            ref={inputRef}
            type="text"
            className="command-palette-input"
            placeholder={t("commandPalette.searchPlaceholder")}
            aria-label={t("commandPalette.searchPlaceholder")}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIndex(0);
            }}
          />
        </div>
        <div
          className="command-palette-results"
          role="listbox"
          aria-label={t("commandPalette.resultsLabel")}
        >
          {filteredCommands.length > 0 ? (
            filteredCommands.map((cmd, index) => {
              const Icon = cmd.icon;
              const isActive = index === activeIndex;
              return (
                <div
                  key={cmd.id}
                  role="option"
                  aria-selected={isActive}
                  className={`command-palette-item${isActive ? " active" : ""}`}
                  onClick={() => {
                    cmd.action();
                    onClose();
                  }}
                  onMouseEnter={() => setActiveIndex(index)}
                >
                  <div className="command-palette-item-icon" aria-hidden>
                    <Icon size={18} strokeWidth={2} />
                  </div>
                  <div className="command-palette-item-content">
                    <div className="command-palette-item-title">{cmd.title}</div>
                    <div className="command-palette-item-description">
                      {cmd.description}
                    </div>
                  </div>
                  {cmd.shortcut && (
                    <div className="command-palette-item-shortcut">
                      <kbd>{cmd.shortcut}</kbd>
                    </div>
                  )}
                </div>
              );
            })
          ) : (
            <div className="command-palette-empty">
              {t("commandPalette.empty")}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

// Main App Component
function App() {
  useEffect(() => {
    applyDocumentTheme(readStoredTheme());
  }, []);

  return (
    <VetProvider>
      <ClinicProvider>
        <div className="App">
          <Router />
          <Toaster />
          <SpeedInsights />
        </div>
      </ClinicProvider>
    </VetProvider>
  );
}

// Router Component
const Router = () => {
  const { veterinarian, loading, platformAdmin, refreshProfile, patchVeterinarian } = useVet();
  const navigate = useNavigate();
  const location = useLocation();
  const [currentView, setCurrentView] = useState(
    veterinarian ? "dashboard" : "landing",
  );
  const [isCmdkOpen, setCmdkOpen] = useState(false);
  const [selectedConsultationId, setSelectedConsultationId] = useState(null);
  const [consultationEntryMode, setConsultationEntryMode] = useState("standard");
  const [clinicalContext, setClinicalContext] = useState(null);
  const [chartPatientId, setChartPatientId] = useState(null);
  const [cedulaFlow, setCedulaFlowRaw] = useState(() => loadCedulaFlow());
  const setCedulaFlow = useCallback((flowOrUpdater) => {
    setCedulaFlowRaw((prev) => {
      const next =
        typeof flowOrUpdater === "function" ? flowOrUpdater(prev) : flowOrUpdater;
      saveCedulaFlow(next);
      return next;
    });
  }, []);
  const [isInitialized, setIsInitialized] = useState(false);
  const [trialSurveyOfferOpen, setTrialSurveyOfferOpen] = useState(false);
  const [trialSurveyOffer, setTrialSurveyOffer] = useState(null);
  const trialSurveyRequired = shouldShowTrialSurvey(veterinarian);
  const trialSurveyVisible = trialSurveyRequired || trialSurveyOfferOpen;

  const portalOrganizationId = (() => {
    const match = location.pathname.match(/^\/solicitar-cita\/([^/]+)/);
    return match ? match[1] : null;
  })();

  useEffect(() => {
    if (!trialSurveyVisible || !veterinarian?.id) return;
    let cancelled = false;
    fetch(`${BACKEND_URL}/api/trial-survey/status`, {
      headers: getAuthHeaders(veterinarian.id),
    })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (!cancelled && data?.offer) {
          setTrialSurveyOffer(data.offer);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [trialSurveyVisible, veterinarian?.id]);

  useEffect(() => {
    if (veterinarian?.id) {
      void preloadAppNamespaces();
    }
  }, [veterinarian?.id]);

  const handleTrialSurveyCompleted = async (data) => {
    if (data?.completed_at) {
      patchVeterinarian?.({ trial_survey_completed_at: data.completed_at });
    }
    if (data?.offer) {
      setTrialSurveyOffer(data.offer);
    }
    setTrialSurveyOfferOpen(true);
    try {
      await refreshProfile?.();
    } catch {
      /* ignore */
    }
  };

  const navigateSetView = (view) => {
    handleSetView(view);
    const path = VIEW_TO_PATH[view];
    if (path) {
      navigate(path);
    } else if (view === "landing") {
      navigate("/");
    } else if (view === "login") {
      navigate("/login");
    } else if (view === "register") {
      navigate("/registro");
    } else if (view === "resources") {
      navigate("/recursos");
    }
  };

  const accessOptions = { platformAdmin };

  const guardNewConsultation = (onAllowed) => {
    if (canCreateConsultation(veterinarian, accessOptions)) {
      onAllowed();
      return;
    }
    notifyQuotaError(getTrialExhaustedMessage(), () => navigateSetView("membership"));
  };

  const openConsultationWithPatient = (ctx) => {
    guardNewConsultation(() => {
      setClinicalContext(ctx);
      setSelectedConsultationId(null);
      setConsultationEntryMode("standard");
      setCurrentView("new-consultation");
      setIsInitialized(true);
      navigate(VIEW_TO_PATH["new-consultation"]);
    });
  };

  const openLabAnalysisWithPatient = (ctx) => {
    setClinicalContext(ctx || null);
    setSelectedConsultationId(null);
    setConsultationEntryMode("standard");
    setCurrentView("medical-images");
    setIsInitialized(true);
    navigate(VIEW_TO_PATH["medical-images"]);
  };

  // Helper to navigate to consultation with ID
  const openConsultation = (consultationId) => {
    setClinicalContext(null);
    setSelectedConsultationId(consultationId);
    setConsultationEntryMode("standard");
    setCurrentView("new-consultation");
    navigate(VIEW_TO_PATH["new-consultation"]);
  };

  const openExpertConsultation = () => {
    if (!isPremiumMember(veterinarian)) {
      setSelectedConsultationId(null);
      setConsultationEntryMode("standard");
      setCurrentView("membership");
      navigate(VIEW_TO_PATH.membership);
      return;
    }
    setClinicalContext(null);
    setSelectedConsultationId(null);
    setConsultationEntryMode("expert");
    setCurrentView("new-consultation");
    navigate(VIEW_TO_PATH["new-consultation"]);
  };

  // Clear consultation ID when leaving new-consultation view
  const handleSetView = (view) => {
    if (view === "register") {
      trackMetaLead("register_intent");
    }
    if (view !== "new-consultation" && view !== "medical-images") {
      setSelectedConsultationId(null);
      setConsultationEntryMode("standard");
      setClinicalContext(null);
    }
    setCurrentView(view);
    setIsInitialized(true);
  };

  const goToDiagnostico = useCallback(() => {
    setClinicalContext(null);
    setSelectedConsultationId(null);
    setConsultationEntryMode("standard");
    setCurrentView("new-consultation");
    setIsInitialized(true);
    navigate(VIEW_TO_PATH["new-consultation"]);
  }, [navigate]);

  const completeAuthAndEnter = useCallback(
    (freshVetData) => {
      setCedulaFlow(null);

      if (isPetOwnerProfile(freshVetData)) {
        setIsInitialized(true);
        navigate("/consulta");
        return;
      }

      const pendingCheckout = readCheckoutSessionId();
      if (pendingCheckout) {
        setCurrentView("payment-success");
        setIsInitialized(true);
        navigate(`/payment-success?session_id=${encodeURIComponent(pendingCheckout)}`);
        return;
      }

      const redirectPath = consumeAuthRedirect();
      if (redirectPath && PATH_TO_VIEW[redirectPath]) {
        const view = PATH_TO_VIEW[redirectPath];
        setCurrentView(view);
        setIsInitialized(true);
        navigate(redirectPath);
        return;
      }
      if (redirectPath && isPatientChartPath(redirectPath)) {
        const match = redirectPath.match(/^\/app\/pacientes\/([^/]+)$/);
        setChartPatientId(match?.[1] || null);
        setCurrentView("patient-chart");
        setIsInitialized(true);
        navigate(redirectPath);
        return;
      }

      const vetId = freshVetData?.id || veterinarian?.id;
      if (consumeNewUserDiagnosticoRedirect(vetId)) {
        goToDiagnostico();
        return;
      }

      setCurrentView("dashboard");
      setIsInitialized(true);
      navigate(VIEW_TO_PATH.dashboard);
    },
    [goToDiagnostico, navigate, veterinarian?.id],
  );

  useEffect(() => {
    if (portalOrganizationId) {
      setCurrentView("appointment-request");
      return;
    }
    const chartMatch = location.pathname.match(/^\/app\/pacientes\/([^/]+)$/);
    if (chartMatch) {
      setChartPatientId(chartMatch[1]);
      setCurrentView("patient-chart");
      return;
    }
    if (location.pathname === "/app/pacientes") {
      navigate(VIEW_TO_PATH.clients, { replace: true });
      return;
    }
    const view = PATH_TO_VIEW[location.pathname];
    if (view && veterinarian) {
      setCurrentView(view);
    }
    if (location.pathname === "/" && veterinarian) {
      if (isPetOwnerProfile(veterinarian)) {
        navigate("/consulta", { replace: true });
        return;
      }
      setCurrentView("dashboard");
      navigate(VIEW_TO_PATH.dashboard, { replace: true });
    }
    if (isProtectedAppPath(location.pathname) && isPetOwnerProfile(veterinarian)) {
      navigate("/consulta", { replace: true });
      return;
    }
    if (location.pathname === "/login") setCurrentView("login");
    if (location.pathname === "/registro") setCurrentView("register");
    if (location.pathname === "/recursos") setCurrentView("resources");
    if (location.pathname === "/payment-success") {
      setCurrentView(veterinarian ? "payment-success" : "login");
    }
    if (
      !portalOrganizationId &&
      !isKnownRoutePath(location.pathname) &&
      !(isProtectedAppPath(location.pathname) && !veterinarian)
    ) {
      setCurrentView("not-found");
    }
  }, [location.pathname, veterinarian, navigate, portalOrganizationId]);

  // Command Palette (Ctrl/Cmd+K)
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "k") {
        e.preventDefault();
        setCmdkOpen(true);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  // Sin sesión: rutas /app/* → login (guardando destino para después del login)
  useEffect(() => {
    if (!veterinarian && !loading) {
      if (isProtectedAppPath(location.pathname)) {
        storeAuthRedirect(location.pathname);
        setCurrentView("login");
        setIsInitialized(true);
        if (location.pathname !== "/login") {
          navigate("/login", { replace: true });
        }
        return;
      }
      // Recuperar pantalla de cédula tras refresh (flujo en sessionStorage).
      const pendingCedulaFlow = loadCedulaFlow();
      if (pendingCedulaFlow?.veterinarian_id) {
        setCurrentView("cedula-verification");
        setIsInitialized(true);
        return;
      }
      // No pisar rutas públicas (login, registro, recursos, etc.)
      if (
        location.pathname === "/login" ||
        location.pathname === "/registro" ||
        location.pathname === "/recursos" ||
        location.pathname === "/payment-success" ||
        location.pathname === "/captura-landing" ||
        isAppointmentRequestPath(location.pathname) ||
        isOwnerConsultaPath(location.pathname)
      ) {
        setIsInitialized(true);
        return;
      }
      if (location.pathname === "/" || !isKnownRoutePath(location.pathname)) {
        setCurrentView(location.pathname === "/" ? "landing" : "not-found");
      }
      setIsInitialized(true);
    }
  }, [veterinarian, loading, location.pathname, navigate]);

  // URL parameter handling for payment success - Solo ejecutar una vez al montar
  useEffect(() => {
    if (isInitialized) return; // No ejecutar si ya se inicializó la vista
    
    const urlParams = new URLSearchParams(window.location.search);
    const sessionId = urlParams.get("session_id");
    const view = urlParams.get("view");

    if (sessionId) {
      storeCheckoutSessionId(sessionId);
      if (veterinarian) {
        setCurrentView("payment-success");
        setIsInitialized(true);
      } else {
        setCurrentView("login");
        setIsInitialized(true);
      }
    } else if (view && view !== "profile") {
      setCurrentView(view);
      setIsInitialized(true);
    } else if (view === "profile") {
      urlParams.delete("view");
      const query = urlParams.toString();
      const newUrl = `${window.location.pathname}${query ? `?${query}` : ""}`;
      window.history.replaceState(null, "", newUrl);
      setIsInitialized(true);
    } else if (veterinarian && !isInitialized) {
      // Solo redirigir al dashboard si no se ha inicializado y hay un veterinarian
      // Esto solo ocurre al cargar la página inicialmente
      setCurrentView("dashboard");
      setIsInitialized(true);
    } else if (!veterinarian && !isInitialized) {
      const path = window.location.pathname;
      if (isProtectedAppPath(path)) {
        storeAuthRedirect(path);
        setCurrentView("login");
      } else if (path === "/login") {
        setCurrentView("login");
      } else if (path === "/registro") {
        setCurrentView("register");
      } else if (path === "/recursos") {
        setCurrentView("resources");
      } else if (path === "/payment-success") {
        setCurrentView("login");
      } else if (!isKnownRoutePath(path) && path !== "/") {
        setCurrentView("not-found");
      } else {
        setCurrentView("landing");
      }
      setIsInitialized(true);
    }
  }, []); // Solo ejecutar una vez al montar, no cuando cambia veterinarian

  const views = {
    landing: <LandingPage setView={handleSetView} />,
    resources: (
      <AppShell fullBleed>
        <LandingResourcesPage setView={handleSetView} />
      </AppShell>
    ),
    register: (
      <AppShell fullBleed>
        <RegisterEntryPage
          setView={handleSetView}
          setCedulaFlow={setCedulaFlow}
          onAuthSuccess={completeAuthAndEnter}
        />
      </AppShell>
    ),
    login: (
      <AppShell fullBleed>
        <LoginPage
          setView={navigateSetView}
          setCedulaFlow={setCedulaFlow}
          onAuthSuccess={completeAuthAndEnter}
        />
      </AppShell>
    ),
    "cedula-verification": (
      <AppShell fullBleed>
        <CedulaVerificationPage
          setView={handleSetView}
          cedulaFlow={cedulaFlow}
          setCedulaFlow={setCedulaFlow}
          onAuthSuccess={completeAuthAndEnter}
        />
      </AppShell>
    ),
    dashboard: (
      <ClinicShell setView={navigateSetView}>
        <div className="clinic-page clinic-dashboard-unified">
          <ClinicDashboardPage
            setView={navigateSetView}
            onStartConsultation={openConsultationWithPatient}
            onExpertConsultation={openExpertConsultation}
          />
          <div className="clinic-dashboard-cds-bridge" id="dashboard-cds-panel">
          <Dashboard
            embedded
            setView={navigateSetView}
            openConsultation={openConsultation}
            openExpertConsultation={openExpertConsultation}
          />
          </div>
        </div>
      </ClinicShell>
    ),
    clients: (
      <ClinicShell setView={navigateSetView}>
        <ClientsPatientsPage
          onStartConsultation={openConsultationWithPatient}
          onStartLabAnalysis={openLabAnalysisWithPatient}
          onViewConsultation={openConsultation}
          onOpenPatientChart={(patientId) => navigate(`/app/pacientes/${patientId}`)}
        />
      </ClinicShell>
    ),
    patients: (
      <ClinicShell setView={navigateSetView}>
        <ClientsPatientsPage
          onStartConsultation={openConsultationWithPatient}
          onStartLabAnalysis={openLabAnalysisWithPatient}
          onViewConsultation={openConsultation}
          onOpenPatientChart={(patientId) => navigate(`/app/pacientes/${patientId}`)}
        />
      </ClinicShell>
    ),
    "patient-chart": (
      <ClinicShell setView={navigateSetView}>
        <PatientClinicalChartPage
          patientId={chartPatientId}
          onStartConsultation={openConsultationWithPatient}
          onStartLabAnalysis={openLabAnalysisWithPatient}
          onViewConsultation={openConsultation}
        />
      </ClinicShell>
    ),
    agenda: (
      <ClinicShell setView={navigateSetView}>
        <AgendaPage onStartConsultation={openConsultationWithPatient} />
      </ClinicShell>
    ),
    inventory: (
      <ClinicShell setView={navigateSetView}>
        <MembershipFeatureGate feature={MEMBERSHIP_FEATURES.inventory} setView={navigateSetView}>
          <InventoryPage />
        </MembershipFeatureGate>
      </ClinicShell>
    ),
    billing: (
      <ClinicShell setView={navigateSetView}>
        <MembershipFeatureGate feature={MEMBERSHIP_FEATURES.billing} setView={navigateSetView}>
          <BillingPage />
        </MembershipFeatureGate>
      </ClinicShell>
    ),
    reports: (
      <ClinicShell setView={navigateSetView}>
        <MembershipFeatureGate feature={MEMBERSHIP_FEATURES.reports} setView={navigateSetView}>
          <ReportsPage />
        </MembershipFeatureGate>
      </ClinicShell>
    ),
    tools: (
      <ClinicShell setView={navigateSetView}>
        <ToolsPage setView={navigateSetView} />
      </ClinicShell>
    ),
    settings: (
      <ClinicShell setView={navigateSetView}>
        <SettingsPage setView={navigateSetView} />
      </ClinicShell>
    ),
    help: (
      <ClinicShell setView={navigateSetView}>
        <HelpCenterPage setView={navigateSetView} />
      </ClinicShell>
    ),
    admin: (
      <ClinicShell setView={navigateSetView}>
        <AdminPage />
      </ClinicShell>
    ),
    "new-consultation": (
      <ClinicShell setView={navigateSetView}>
        <NewConsultation
          setView={navigateSetView}
          existingConsultationId={selectedConsultationId}
          entryMode={consultationEntryMode}
          clinicalContext={clinicalContext}
          onClinicalContextChange={setClinicalContext}
        />
      </ClinicShell>
    ),
    "consultation-history": (
      <ClinicShell setView={navigateSetView}>
        <ConsultationHistoryPage
          setView={navigateSetView}
          openConsultation={openConsultation}
          onOpenPatientChart={(patientId) => navigate(`/app/pacientes/${patientId}`)}
        />
      </ClinicShell>
    ),
    "medical-images": (
      <ClinicShell setView={navigateSetView}>
        <MembershipFeatureGate feature={MEMBERSHIP_FEATURES.medicalImages} setView={navigateSetView}>
          <MedicalImagesPage
            setView={navigateSetView}
            clinicalContext={clinicalContext}
            onClinicalContextChange={setClinicalContext}
          />
        </MembershipFeatureGate>
      </ClinicShell>
    ),
    membership: veterinarian ? (
      <ClinicShell setView={navigateSetView}>
        <MembershipPage setView={navigateSetView} />
      </ClinicShell>
    ) : (
      <AppShell fullBleed>
        <MembershipPage setView={navigateSetView} />
      </AppShell>
    ),
    "payment-success": (
      <AppShell fullBleed>
        <PaymentSuccessPage setView={handleSetView} />
      </AppShell>
    ),
    profile: (
      <ClinicShell setView={navigateSetView}>
        <ProfilePage setView={navigateSetView} />
      </ClinicShell>
    ),
    "not-found": (
      <AppShell fullBleed>
        <NotFoundPage setView={handleSetView} />
      </AppShell>
    ),
  };

  const membershipExpiredAllowedViews = new Set([
    "membership",
    "payment-success",
    "profile",
    "help",
  ]);
  const showMembershipExpiredGate =
    Boolean(veterinarian) &&
    isMembershipExpired(veterinarian, { platformAdmin }) &&
    !membershipExpiredAllowedViews.has(currentView);
  const expiredPlanName = veterinarian?.membership_type
    ? getPlanDisplayName(veterinarian.membership_type.toLowerCase())
    : null;

  return (
    <>
      {location.pathname === "/captura-landing" ? (
        <main id="main-content" className="app-main">
          <LandingScreenshotCapturePage />
        </main>
      ) : isOwnerConsultaPath(location.pathname) ? (
        <main id="main-content" className="app-main app-main--owner">
          <Suspense fallback={<LoadingScreen />}>
            <OwnerApp />
          </Suspense>
        </main>
      ) : (
        <>
      <main id="main-content" className="app-main">
        {portalOrganizationId ? (
          <AppShell>
            <AppointmentRequestPortal organizationId={portalOrganizationId} />
          </AppShell>
        ) : showMembershipExpiredGate ? (
          <AppShell fullBleed>
            <MembershipAccessDeniedPage
              setView={navigateSetView}
              planName={expiredPlanName}
            />
          </AppShell>
        ) : (
          <Suspense fallback={<LoadingScreen />}>
            {views[currentView] || <NotFoundPage setView={handleSetView} />}
          </Suspense>
        )}
      </main>
      <SupportChatWidget currentView={currentView} />
      <CommandPalette
        isOpen={isCmdkOpen}
        onClose={() => setCmdkOpen(false)}
        setView={navigateSetView}
        openExpertConsultation={openExpertConsultation}
        veterinarian={veterinarian}
      />
      {veterinarian && !isPetOwnerProfile(veterinarian) ? (
        <TrialSurveyModal
          open={trialSurveyVisible}
          mandatory={trialSurveyRequired}
          onOpenChange={(next) => {
            if (!next) setTrialSurveyOfferOpen(false);
          }}
          veterinarian={veterinarian}
          offer={trialSurveyOffer}
          onCompleted={handleTrialSurveyCompleted}
          onGoMembership={() => navigateSetView("membership")}
        />
      ) : null}
        </>
      )}
    </>
  );
};

// Register Page
const RegisterEntryPage = ({ setView, setCedulaFlow, onAuthSuccess }) => {
  const [searchParams] = useSearchParams();
  const inviteToken = (searchParams.get("invite") || "").trim();
  if (inviteToken) {
    return (
      <InviteRegisterPage
        setView={setView}
        setCedulaFlow={setCedulaFlow}
        onAuthSuccess={onAuthSuccess}
      />
    );
  }
  return <RegisterPage setView={setView} setCedulaFlow={setCedulaFlow} />;
};

const RegisterPage = ({ setView, setCedulaFlow }) => {
  const { t } = useTranslation("auth");
  const [formData, setFormData] = useState({
    nombre: "",
    email: "",
    telefono: "",
    profesional_pais: "MX",
    cedula_profesional: "",
    especialidad: "",
    años_experiencia: "",
    institucion: "",
    password: "",
    password_confirm: "",
  });
  const [cedulaFile, setCedulaFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [showTermsModal, setShowTermsModal] = useState(false);

  const handleAcceptTerms = () => {
    setAcceptedTerms(true);
    setShowTermsModal(false);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();

    if (!acceptedTerms) {
      notifyError(t("register.errors.terms"));
      return;
    }
    const phoneDigits = String(formData.telefono || "").replace(/\D/g, "");
    if (phoneDigits.length < 8) {
      notifyError(t("register.errors.phone"));
      return;
    }
    if (!formData.especialidad?.trim()) {
      notifyError(t("register.errors.specialty"));
      return;
    }
    const passwordError = getPasswordValidationError(formData.password);
    if (passwordError) {
      notifyError(passwordError);
      return;
    }
    const password = normalizePasswordInput(formData.password);
    const passwordConfirm = normalizePasswordInput(formData.password_confirm);
    if (password !== passwordConfirm) {
      notifyError(t("register.errors.passwordMismatch"));
      return;
    }

    setLoading(true);
    notifyError("");

    try {
      const response = await fetch(`${BACKEND_URL}/api/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...formData,
          años_experiencia: parseInt(formData.años_experiencia, 10),
          password,
        }),
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || t("register.errors.registerFailed"));
      }

      const vetData = await response.json();
      persistAuthFromResponse(vetData);
      trackMetaCompleteRegistration(vetData?.id);
      trackProductEvent("signup_completed", {
        has_license_document: Boolean(cedulaFile),
        country: formData.profesional_pais,
      });
      // Flujo de cédula: verificar con el documento adjunto o posponerlo.
      setCedulaFlow?.({
        source: "register",
        veterinarian_id: vetData?.id,
        email: formData.email,
        cedula_profesional: formData.cedula_profesional,
        expected_nombre: formData.nombre,
        needs_upload: !cedulaFile,
        file: cedulaFile,
        login_password: password,
      });
      markNewUserDiagnosticoRedirect(vetData?.id);
      setView("cedula-verification");
    } catch (err) {
      notifyError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <AuthPageShell setView={setView} wide>
          <h2>{t("register.title")}</h2>
          <p>{t("register.subtitle")}</p>

          <form onSubmit={handleSubmit} className="auth-form">
            <div className="form-row">
              <div className="form-group">
                <Label htmlFor="reg-nombre">{t("register.name")}</Label>
                <Input
                  id="reg-nombre"
                  type="text"
                  required
                  autoComplete="name"
                  value={formData.nombre}
                  onChange={(e) =>
                    setFormData({ ...formData, nombre: e.target.value })
                  }
                  placeholder={t("register.namePlaceholder")}
                  className="mt-1.5 h-11 min-h-11 bg-background"
                />
              </div>
              <div className="form-group">
                <Label htmlFor="reg-email">{t("register.email")}</Label>
                <Input
                  id="reg-email"
                  type="email"
                  required
                  autoComplete="email"
                  value={formData.email}
                  onChange={(e) =>
                    setFormData({ ...formData, email: e.target.value })
                  }
                  placeholder={t("register.emailPlaceholder")}
                  className="mt-1.5 h-11 min-h-11 bg-background"
                />
              </div>
            </div>

            <div className="form-row">
              <div className="form-group">
                <Label htmlFor="reg-telefono">{t("register.phone")}</Label>
                <Input
                  id="reg-telefono"
                  type="tel"
                  required
                  autoComplete="tel"
                  inputMode="tel"
                  value={formData.telefono}
                  onChange={(e) =>
                    setFormData({ ...formData, telefono: e.target.value })
                  }
                  placeholder={t("register.phonePlaceholder")}
                  className="mt-1.5 h-11 min-h-11 bg-background"
                  aria-describedby="reg-telefono-hint"
                />
                <p id="reg-telefono-hint" className="mt-1.5 text-xs text-muted-foreground">
                  {t("register.phoneHint")}
                </p>
              </div>
            </div>

            <div className="form-row">
              <div className="form-group">
                <Label htmlFor="reg-password">{t("register.password")}</Label>
                <Input
                  id="reg-password"
                  type="password"
                  required
                  minLength={6}
                  autoComplete="new-password"
                  passwordrules={PASSWORD_RULES_ATTR}
                  value={formData.password}
                  onChange={(e) =>
                    setFormData({ ...formData, password: e.target.value })
                  }
                  placeholder={t("register.passwordPlaceholder")}
                  className="mt-1.5 h-11 min-h-11 bg-background"
                  aria-describedby="reg-password-hint"
                />
                <PasswordRequirementsHint
                  password={formData.password}
                  className="mt-2"
                  id="reg-password-hint"
                  variant="auth"
                />
              </div>
              <div className="form-group">
                <Label htmlFor="reg-password-confirm">{t("register.passwordConfirm")}</Label>
                <Input
                  id="reg-password-confirm"
                  type="password"
                  required
                  minLength={6}
                  autoComplete="new-password"
                  value={formData.password_confirm}
                  onChange={(e) =>
                    setFormData({ ...formData, password_confirm: e.target.value })
                  }
                  placeholder={t("register.passwordConfirmPlaceholder")}
                  className="mt-1.5 h-11 min-h-11 bg-background"
                />
              </div>
            </div>

            <div className="form-row">
              <div className="form-group">
                <Label htmlFor="reg-pais">{t("register.country")}</Label>
                <Select
                  value={formData.profesional_pais}
                  onValueChange={(v) =>
                    setFormData({ ...formData, profesional_pais: v })
                  }
                >
                  <SelectTrigger
                    id="reg-pais"
                    className="auth-select-trigger mt-1.5 h-11 w-full bg-background"
                  >
                    <SelectValue placeholder={t("register.countryPlaceholder")} />
                  </SelectTrigger>
                  <SelectContent>
                    {LATAM_COUNTRIES.map((c) => (
                      <SelectItem key={c.code} value={c.code}>
                        {c.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="form-group">
                <Label htmlFor="reg-cedula">{t("register.license")}</Label>
                <Input
                  id="reg-cedula"
                  type="text"
                  required
                  value={formData.cedula_profesional}
                  onChange={(e) =>
                    setFormData({
                      ...formData,
                      cedula_profesional: e.target.value,
                    })
                  }
                  placeholder={t("register.licensePlaceholder")}
                  className="mt-1.5 h-11 min-h-11 bg-background"
                />
              </div>
            </div>

            <div className="form-group">
              <Label htmlFor="reg-cedula-file">{t("register.licenseFile")}</Label>
              <Input
                id="reg-cedula-file"
                type="file"
                accept="application/pdf,image/png,image/jpeg"
                className="mt-1.5 h-auto min-h-10 cursor-pointer border-dashed bg-background py-2 file:mr-3 file:cursor-pointer"
                onChange={(e) => setCedulaFile(e.target.files?.[0] || null)}
              />
              <p className="mt-2 text-xs text-muted-foreground">
                {t("register.licenseFileHint")}
              </p>
            </div>

            <div className="form-group">
              <Label htmlFor="reg-especialidad">{t("register.specialty")}</Label>
              <Select
                value={formData.especialidad || undefined}
                onValueChange={(v) =>
                  setFormData({ ...formData, especialidad: v })
                }
              >
                <SelectTrigger
                  id="reg-especialidad"
                  className="auth-select-trigger mt-1.5 h-11 w-full bg-background"
                >
                  <SelectValue placeholder={t("register.specialtyPlaceholder")} />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="Pequeñas Especies">
                    {t("register.specialties.small")}
                  </SelectItem>
                  <SelectItem value="Animales de Producción">
                    {t("register.specialties.production")}
                  </SelectItem>
                  <SelectItem value="Equinos">{t("register.specialties.equine")}</SelectItem>
                  <SelectItem value="Animales Exóticos">
                    {t("register.specialties.exotic")}
                  </SelectItem>
                  <SelectItem value="Medicina Preventiva">
                    {t("register.specialties.preventive")}
                  </SelectItem>
                  <SelectItem value="Patología">{t("register.specialties.pathology")}</SelectItem>
                  <SelectItem value="Cirugía">{t("register.specialties.surgery")}</SelectItem>
                  <SelectItem value="Medicina Interna">
                    {t("register.specialties.internal")}
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="form-row">
              <div className="form-group">
                <Label htmlFor="reg-experiencia">{t("register.experience")}</Label>
                <Input
                  id="reg-experiencia"
                  type="number"
                  required
                  min={0}
                  max={50}
                  inputMode="numeric"
                  value={formData.años_experiencia}
                  onChange={(e) =>
                    setFormData({
                      ...formData,
                      años_experiencia: e.target.value,
                    })
                  }
                  placeholder="5"
                  className="mt-1.5 h-11 min-h-11 bg-background"
                />
              </div>
              <div className="form-group">
                <Label htmlFor="reg-institucion">{t("register.institution")}</Label>
                <Input
                  id="reg-institucion"
                  type="text"
                  required
                  value={formData.institucion}
                  onChange={(e) =>
                    setFormData({ ...formData, institucion: e.target.value })
                  }
                  placeholder={t("register.institutionPlaceholder")}
                  className="mt-1.5 h-11 min-h-11 bg-background"
                />
              </div>
            </div>

            <div className="form-group mt-5">
              <div className="flex items-start gap-3">
                <Checkbox
                  id="reg-terms"
                  checked={acceptedTerms}
                  onCheckedChange={(v) => {
                    const next = v === true;
                    if (next && !acceptedTerms) {
                      setShowTermsModal(true);
                      return;
                    }
                    setAcceptedTerms(next);
                  }}
                  className="mt-1"
                  aria-describedby="reg-terms-desc"
                />
                <Label
                  htmlFor="reg-terms"
                  id="reg-terms-desc"
                  className="cursor-pointer text-sm font-normal leading-relaxed"
                >
                  {t("register.termsBefore")}{" "}
                  <button
                    type="button"
                    className="font-medium text-primary underline underline-offset-4 hover:no-underline"
                    onClick={(e) => {
                      e.preventDefault();
                      setShowTermsModal(true);
                    }}
                  >
                    {t("register.termsLink")}
                  </button>{" "}
                  {t("register.termsAfter")}
                  {acceptedTerms && (
                    <span className="ml-2 text-green-600 dark:text-green-400" aria-hidden>
                      ✓
                    </span>
                  )}
                </Label>
              </div>
            </div>

            <Button
              type="submit"
              disabled={loading || !acceptedTerms}
              className="w-full"
            >
              {loading ? t("register.submitting") : t("register.submit")}
            </Button>
          </form>

          <div className="auth-footer">
            {t("register.haveAccount")}{" "}
            <button onClick={() => setView("login")} className="link-btn">
              {t("register.loginLink")}
            </button>
          </div>
      </AuthPageShell>

      <TermsAndConditionsModal
        isOpen={showTermsModal}
        onClose={() => setShowTermsModal(false)}
        onAccept={handleAcceptTerms}
      />
    </>
  );
};

// Login Page
const LoginPage = ({ setView, setCedulaFlow, onAuthSuccess }) => {
  const { t } = useTranslation("auth");
  const { login, loginWithEmailPassword, loginWithMagicLink } = useVet();
  const [formData, setFormData] = useState({
    email: "",
    password: "",
    cedula_profesional: "",
  });
  const [legacyLogin, setLegacyLogin] = useState(false);
  const [loading, setLoading] = useState(false);
  const [pending2FA, setPending2FA] = useState(false);
  const [challengeNonce, setChallengeNonce] = useState(null);
  const [twoFactorCode, setTwoFactorCode] = useState("");
  const [verifying2FA, setVerifying2FA] = useState(false);
  const [showPrivacyModal, setShowPrivacyModal] = useState(false);
  const [supaEmail, setSupaEmail] = useState("");
  const [supaPassword, setSupaPassword] = useState("");
  const [supaInfo, setSupaInfo] = useState("");

  const handlePrivacyAccept = () => {
    localStorage.setItem("sv_privacy_accepted", "true");
    setShowPrivacyModal(false);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    notifyError("");

    try {
      const loginBody = legacyLogin
        ? {
            email: formData.email,
            cedula_profesional: formData.cedula_profesional,
          }
        : {
            email: formData.email,
            password: normalizePasswordInput(formData.password),
          };

      const vetData = await fetchJsonWithRetry(
        `${getBackendUrl()}/api/auth/login`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(loginBody),
        },
        { timeoutMs: 45000, retries: 2 },
      );

      // Check if 2FA is required
      if (vetData.status === "pending_2fa" && vetData.nonce) {
        setChallengeNonce(vetData.nonce);
        setPending2FA(true);
        setLoading(false);
        return;
      }

      // Gating: requiere flujo de cédula
      if (vetData.status === "requires_cedula_flow") {
        persistAuthFromResponse(vetData);
        setCedulaFlow?.({
          source: "login",
          veterinarian_id: vetData?.veterinarian_id,
          email: vetData?.email || formData.email,
          cedula_profesional:
            vetData?.cedula_profesional || formData.cedula_profesional,
          expected_nombre: vetData?.expected_nombre || "",
          needs_upload: !!vetData?.needs_upload,
          verification_status: vetData?.verification_status,
          message: vetData?.message,
          cedula_skip_count: vetData?.cedula_skip_count,
          can_skip: vetData?.can_skip,
          // Solo en memoria (no se persiste en sessionStorage) para finalizar el flujo.
          login_password: legacyLogin
            ? undefined
            : normalizePasswordInput(formData.password),
        });
        setView("cedula-verification");
        return;
      }

      login(vetData);
      if (onAuthSuccess) {
        onAuthSuccess(vetData);
      } else {
        const redirectPath = consumeAuthRedirect();
        if (redirectPath && PATH_TO_VIEW[redirectPath]) {
          setView(PATH_TO_VIEW[redirectPath]);
        } else {
          setView("dashboard");
        }
      }
    } catch (err) {
      notifyError(friendlyFetchError(err, getBackendUrl()));
    } finally {
      setLoading(false);
    }
  };

  const handleVerify2FA = async (e) => {
    e.preventDefault();
    if (!challengeNonce) {
      notifyError(t("loginErrors.twoFactorChallenge"));
      return;
    }

    setVerifying2FA(true);
    notifyError("");

    try {
      const response = await fetch(`${BACKEND_URL}/api/auth/verify-2fa`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nonce: challengeNonce, code: twoFactorCode }),
      });

      if (!response.ok) {
        const raw = await response.text().catch(() => "");
        let errorData = {};
        try {
          errorData = raw ? JSON.parse(raw) : {};
        } catch (e) {}
        const detail =
          errorData?.detail ||
          (raw ? raw.slice(0, 140) : null) ||
          t("loginErrors.serverError", { status: response.status });
        throw new Error(detail);
      }

      const raw = await response.text().catch(() => "");
      let vetData = null;
      try {
        vetData = raw ? JSON.parse(raw) : null;
      } catch (e) {}
      if (!vetData) {
        throw new Error(t("loginErrors.invalidServerResponse"));
      }
      login(vetData);
      if (onAuthSuccess) {
        onAuthSuccess(vetData);
      } else {
        setView("dashboard");
      }
    } catch (err) {
      notifyError(friendlyFetchError(err, getBackendUrl()));
    } finally {
      setVerifying2FA(false);
      setTwoFactorCode("");
    }
  };

  const resetToLogin = () => {
    setPending2FA(false);
    setChallengeNonce(null);
    setTwoFactorCode("");
    notifyError("");
  };

  const handleSupabaseLogin = async (e) => {
    e.preventDefault();
    notifyError("");
    setSupaInfo("");
    if (!supaEmail || !supaPassword) {
      notifyError(t("loginErrors.emailPasswordRequired"));
      return;
    }
    try {
      setLoading(true);
      await loginWithEmailPassword(supaEmail, supaPassword);
      setSupaInfo(t("loginErrors.supabaseSuccess"));
      setView("dashboard");
    } catch (err) {
      notifyError(err.message || t("loginErrors.supabaseLogin"));
    } finally {
      setLoading(false);
    }
  };

  const handleSupabaseMagicLink = async () => {
    notifyError("");
    setSupaInfo("");
    if (!supaEmail) {
      notifyError(t("loginErrors.magicLinkEmail"));
      return;
    }
    try {
      setLoading(true);
      await loginWithMagicLink(supaEmail);
      setSupaInfo(t("loginErrors.magicLinkSent"));
    } catch (err) {
      notifyError(err.message || t("loginErrors.magicLinkError"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <SignIn
        setView={setView}
        formData={formData}
        setFormData={setFormData}
        legacyLogin={legacyLogin}
        setLegacyLogin={setLegacyLogin}
        loading={loading}
        pending2FA={pending2FA}
        twoFactorCode={twoFactorCode}
        setTwoFactorCode={setTwoFactorCode}
        verifying2FA={verifying2FA}
        onSubmit={handleSubmit}
        onVerify2FA={handleVerify2FA}
        onResetToLogin={resetToLogin}
      />
      <PrivacyModal isOpen={showPrivacyModal} onAccept={handlePrivacyAccept} />
    </>
  );
};

// Verificación de registro profesional (documento + revisión; SEP opcional MX)
const CedulaVerificationPage = ({ setView, cedulaFlow, setCedulaFlow, onAuthSuccess }) => {
  const { t } = useTranslation("auth");
  const { login } = useVet();
  const [nombre, setNombre] = useState("");
  const [matricula, setMatricula] = useState("");
  const [file, setFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [info, setInfo] = useState("");
  const [verificationStatus, setVerificationStatus] = useState("");

  useEffect(() => {
    notifyError("");
    setInfo("");
    setVerificationStatus(cedulaFlow?.verification_status || "");
    setNombre(cedulaFlow?.expected_nombre || "");
    setMatricula(cedulaFlow?.cedula_profesional || "");
    setFile(cedulaFlow?.file || null);
  }, [cedulaFlow]);

  const vetId = cedulaFlow?.veterinarian_id;
  const email = cedulaFlow?.email;

  useEffect(() => {
    if (!vetId) return;
    let cancelled = false;
    (async () => {
      try {
        const resp = await fetch(`${BACKEND_URL}/api/auth/profile`, {
          headers: getAuthHeaders(vetId),
        });
        if (!resp.ok || cancelled) return;
        const profile = await resp.json();
        const profileMatricula = (profile?.cedula_profesional || "").trim();
        const hasDocument = Boolean(profile?.cedula_document_url);
        setCedulaFlow?.((prev) =>
          prev
            ? {
                ...prev,
                cedula_profesional: profileMatricula || prev.cedula_profesional,
                expected_nombre: prev.expected_nombre || profile?.nombre || "",
                email: prev.email || profile?.email || "",
                // Tras refresh el File se pierde: exigir re-subida si aún no hay documento en servidor.
                needs_upload: !hasDocument,
                verification_status:
                  profile?.cedula_verification_status || prev.verification_status,
              }
            : prev,
        );
        if (profileMatricula) {
          setMatricula((current) => current || profileMatricula);
        }
        if (!nombre?.trim() && profile?.nombre) {
          setNombre(profile.nombre);
        }
        if (profile?.cedula_verification_status) {
          setVerificationStatus(profile.cedula_verification_status);
        }
      } catch {
        /* perfil opcional si aún no hay sesión */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [vetId, setCedulaFlow]);

  if (!cedulaFlow?.veterinarian_id) {
    return (
      <AuthPageShell setView={setView}>
          <h2>{t("cedula.noSessionTitle")}</h2>
          <p>{t("cedula.noSessionBody")}</p>
          <Button className="w-full" onClick={() => setView("login")}>
            {t("cedula.goLogin")}
          </Button>
      </AuthPageShell>
    );
  }

  const cedula_profesional = (matricula || cedulaFlow.cedula_profesional || "").trim();
  const needsUpload = !!cedulaFlow.needs_upload;
  const canSkip = cedulaFlow?.can_skip !== false; // Por defecto true si no se especifica
  const skipCount = cedulaFlow?.cedula_skip_count || 0;
  const remainingSkips = 3 - skipCount;
  const showMatriculaField = !cedula_profesional;
  const verificationStatusLabel = verificationStatus
    ? t(`cedula.status.${verificationStatus}`, { defaultValue: verificationStatus })
    : "";

  const handleUploadAndVerify = async () => {
    notifyError("");
    setInfo("");

    if (!cedula_profesional) {
      notifyError(t("cedula.errors.licenseRequired"));
      return;
    }
    if (!nombre?.trim()) {
      notifyError(t("cedula.errors.nameRequired"));
      return;
    }
    if (needsUpload && !file) {
      notifyError(t("cedula.errors.fileRequired"));
      return;
    }

    setLoading(true);
    try {
      // 1) Upload (si hay archivo)
      if (file) {
        const fd = new FormData();
        fd.append("file", file);
        const up = await fetch(`${BACKEND_URL}/api/cedula/upload`, {
          method: "POST",
          headers: getAuthHeaders(vetId, { skipContentType: true }),
          body: fd,
        });
        if (!up.ok) {
          const errorData = await up.json().catch(() => ({}));
          throw new Error(
            formatApiErrorDetail(errorData.detail, t("cedula.errors.uploadFailed")),
          );
        }
      }

      // 2) Enviar a revisión (SEP automático solo México; resto LATAM manual)
      const vr = await fetch(`${BACKEND_URL}/api/cedula/verify`, {
        method: "POST",
        headers: getAuthHeaders(vetId),
        body: JSON.stringify({
          veterinarian_id: vetId,
          cedula_profesional,
          expected_nombre: nombre,
        }),
      });
      if (!vr.ok) {
        const errorData = await vr.json().catch(() => ({}));
        throw new Error(
          formatApiErrorDetail(errorData.detail, t("cedula.errors.verifyFailed")),
        );
      }
      const verifyData = await vr.json().catch(() => ({}));
      const status = verifyData?.verification_status || "";
      trackProductEvent("cedula_submitted", { status, source: cedulaFlow?.source });
      setVerificationStatus(status);
      setInfo(verifyData?.message || t("cedula.processed"));

      // 3) Si verified (o queda pending por caída SEP/DGP), entrar a la app
      if (status === "verified" || status === "pending") {
        if (status === "verified" && email) {
          notifySuccess(t("cedula.verifiedEmail", { email }));
        }
        const vetData = await finalizeCedulaFlowEntry({
          email,
          cedula_profesional,
          veterinarian_id: vetId,
          login_password: cedulaFlow?.login_password,
          authPayload: verifyData?.access_token ? verifyData : undefined,
        });
        if (vetData?.status === "requires_cedula_flow") {
          throw new Error(vetData?.message || t("cedula.errors.notVerified"));
        }
        login(vetData);
        if (onAuthSuccess) {
          onAuthSuccess(vetData);
        } else {
          setCedulaFlow?.(null);
          setView("dashboard");
        }
      }
    } catch (e) {
      notifyError(friendlyFetchError(e, getBackendUrl()));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthPageShell setView={setView} wide>
          <h2>{t("cedula.title")}</h2>
          <p className="text-sm text-muted-foreground">
            {t("cedula.subtitle")}
          </p>

          <div className="cedula-flow-messages" aria-live="polite">
            {cedulaFlow?.message && (
              <div className="info-message" role="status">
                {cedulaFlow.message}
              </div>
            )}
            {info && (
              <div className="success-message" role="status">
                {info}
              </div>
            )}
          </div>

          <div className="auth-form">
            {showMatriculaField && (
              <div className="form-group">
                <Label htmlFor="cedula-matricula">
                  {t("cedula.licenseLabel")}
                </Label>
                <Input
                  id="cedula-matricula"
                  type="text"
                  value={matricula}
                  onChange={(e) => setMatricula(e.target.value)}
                  placeholder={t("cedula.licensePlaceholder")}
                  autoComplete="off"
                  className="mt-1.5 h-11 min-h-11"
                />
              </div>
            )}

            <div className="form-group">
              <Label htmlFor="cedula-nombre">
                {t("cedula.nameLabel")}
              </Label>
              <Input
                id="cedula-nombre"
                type="text"
                value={nombre}
                onChange={(e) => setNombre(e.target.value)}
                placeholder={t("cedula.namePlaceholder")}
                autoComplete="name"
                className="mt-1.5 h-11 min-h-11"
              />
            </div>

            <div className="form-group">
              <Label htmlFor="cedula-archivo">
                {t("cedula.fileLabel")}
                {needsUpload ? " *" : ""}
              </Label>
              <Input
                id="cedula-archivo"
                type="file"
                accept="application/pdf,image/png,image/jpeg"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                className="mt-1.5 h-auto min-h-10 cursor-pointer border-dashed py-2 file:mr-3 file:cursor-pointer"
              />
              <p className="mt-2 text-xs text-muted-foreground">
                {t("cedula.fileHint")}{" "}
                <a
                  href="mailto:soporte@guiaa.vet"
                  className="inline-flex min-h-11 items-center font-medium text-primary underline-offset-2 hover:underline"
                >
                  soporte@guiaa.vet
                </a>{" "}
                {t("cedula.fileHintEmail")}
              </p>
            </div>

            <Button
              className="w-full"
              onClick={handleUploadAndVerify}
              disabled={loading}
            >
              {loading ? t("cedula.submitting") : t("cedula.submit")}
            </Button>

            {verificationStatus && (
              <p className="cedula-verification-status">
                {t("cedula.currentStatus")} <strong>{verificationStatusLabel}</strong>
              </p>
            )}

            {canSkip && remainingSkips > 0 && (
              <Button
                type="button"
                variant="secondary"
                className="mt-2.5 w-full"
                onClick={async () => {
                  setLoading(true);
                  notifyError("");
                  try {
                    const response = await fetch(`${BACKEND_URL}/api/cedula/skip`, {
                      method: "POST",
                      headers: getAuthHeaders(vetId),
                    });
                    
                    if (!response.ok) {
                      const errorData = await response.json().catch(() => ({}));
                      throw new Error(errorData.detail || t("cedula.errors.skipFailed"));
                    }
                    
                    const skipData = await response.json();
                    trackProductEvent("cedula_skipped", {
                      source: cedulaFlow?.source,
                      remaining_skips: skipData?.remaining_skips,
                    });
                    
                    const vetData = await finalizeCedulaFlowEntry({
                      email,
                      cedula_profesional,
                      veterinarian_id: vetId,
                      login_password: cedulaFlow?.login_password,
                      authPayload: skipData?.access_token ? skipData : undefined,
                    });
                    
                    if (vetData?.status === "requires_cedula_flow") {
                      // Si aún requiere verificación pero ya usó los 3 skips, mostrar error
                      if (skipData.remaining_skips === 0) {
                        notifyError(t("cedula.errors.skipLimit"));
                        setLoading(false);
                        return;
                      }
                      // Actualizar el flow con el nuevo skip count
                      setCedulaFlow({
                        ...cedulaFlow,
                        cedula_skip_count: skipData.cedula_skip_count,
                        can_skip: skipData.remaining_skips > 0,
                        login_password: cedulaFlow?.login_password,
                      });
                      setInfo(skipData.message);
                      setLoading(false);
                      return;
                    }
                    
                    login(vetData);
                    if (onAuthSuccess) {
                      onAuthSuccess(vetData);
                    } else {
                      setCedulaFlow?.(null);
                      setView("dashboard");
                    }
                  } catch (e) {
                    notifyError(friendlyFetchError(e, getBackendUrl()));
                  } finally {
                    setLoading(false);
                  }
                }}
                disabled={loading}
              >
                {loading ? t("cedula.skipProcessing") : t("cedula.skipContinue", { count: remainingSkips })}
              </Button>
            )}

            <Button
              type="button"
              variant="secondary"
              className="mt-2.5 w-full"
              onClick={() => {
                setCedulaFlow?.(null);
                setView("login");
              }}
            >
              {t("cedula.backLogin")}
            </Button>
          </div>
    </AuthPageShell>
  );
};

// Dashboard
const Dashboard = ({ setView, openConsultation, openExpertConsultation, embedded = false }) => {
  const { t, i18n } = useTranslation("clinic");
  const { veterinarian, platformAdmin } = useVet();
  const [stats, setStats] = useState({ consultations: 0, thisMonth: 0, lastMonth: 0, today: 0 });
  const [recentConsultations, setRecentConsultations] = useState([]);
  const [weeklyActivity, setWeeklyActivity] = useState([]);
  const [monthlyActivity, setMonthlyActivity] = useState([]);
  const [weatherData, setWeatherData] = useState(null);
  const [weatherLoading, setWeatherLoading] = useState(false);
  const [theme, setTheme] = useState("light");
  const [showPrivacyModal, setShowPrivacyModal] = useState(false);
  const [dashboardLoading, setDashboardLoading] = useState(true);
  const [buyingConsultations, setBuyingConsultations] = useState(false);
  const [membershipPackages, setMembershipPackages] = useState(DEFAULT_PACKAGES);

  useEffect(() => {
    if (veterinarian) {
      loadDashboardData();
      loadWeatherData();

      // Check privacy acceptance
      const privacyAccepted = localStorage.getItem("sv_privacy_accepted");
      setShowPrivacyModal(!privacyAccepted);
    }
  }, [veterinarian]);

  useEffect(() => {
    let cancelled = false;

    async function loadMembershipCatalog() {
      try {
        const response = await fetch(`${BACKEND_URL}/api/membership/packages`);
        if (!response.ok || cancelled) return;
        const data = await response.json();
        setMembershipPackages(parseMembershipCatalogResponse(data).packages);
      } catch {
        /* fallback DEFAULT_PACKAGES */
      }
    }

    loadMembershipCatalog();
    return () => {
      cancelled = true;
    };
  }, []);

  const handlePrivacyAccept = () => {
    localStorage.setItem("sv_privacy_accepted", "true");
    setShowPrivacyModal(false);
  };

  // Theme initialization (data-theme + clase dark para Tailwind/shadcn)
  useEffect(() => {
    const initial = readStoredTheme();
    setTheme(initial);
    applyDocumentTheme(initial);
  }, []);

  useEffect(() => {
    try {
      applyDocumentTheme(theme);
      localStorage.setItem("sv_theme", theme);
    } catch (e) {}
  }, [theme]);

  const toggleTheme = () => {
    setTheme((t) => (t === "dark" ? "light" : "dark"));
  };

  // Keyboard shortcuts
  useEffect(() => {
    const handleKeyDown = (e) => {
      const isTyping = ["INPUT", "TEXTAREA", "SELECT"].includes(
        document.activeElement?.tagName,
      );
      if (isTyping) return;

      const key = e.key.toLowerCase();
      if (key === "n") handleNewConsultation();
      else if (key === "e" && isPremiumMember(veterinarian)) {
        openExpertConsultation?.();
      }       else if (key === "h") setView("consultation-history"); else if (key === "m") setView("membership");
      else if (key === "p") setView("profile");
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [setView, openExpertConsultation, veterinarian]);

  const loadDashboardData = async () => {
    try {
      // Cargar desde MongoDB directamente
      const response = await fetch(
        `${BACKEND_URL}/api/consultations/${veterinarian.id}/history`,
        { headers: getAuthHeaders(veterinarian.id) },
      );
      let consultations = [];
      
      if (response.ok) {
        const data = await response.json();
        consultations = data.consultations || [];
      } else {
        console.warn("Error loading consultations:", response.status);
      }
      const now = new Date();

      const thisMonth = consultations.filter((c) => {
        const date = new Date(c.created_at);
        return (
          date.getMonth() === now.getMonth() &&
          date.getFullYear() === now.getFullYear()
        );
      }).length;

      const lastMonth = consultations.filter((c) => {
        const date = new Date(c.created_at);
        const prevMonth = new Date(now.getFullYear(), now.getMonth() - 1, 1);
        return (
          date.getMonth() === prevMonth.getMonth() &&
          date.getFullYear() === prevMonth.getFullYear()
        );
      }).length;

      const todayCount = consultations.filter((c) => {
        if (!c.created_at) return false;
        const date = new Date(c.created_at);
        return (
          date.getDate() === now.getDate() &&
          date.getMonth() === now.getMonth() &&
          date.getFullYear() === now.getFullYear()
        );
      }).length;

      setStats({
        consultations: consultations.length,
        thisMonth,
        lastMonth,
        today: todayCount,
      });

      // Series de actividad para los KPIs (últimos 7 días y últimos 6 meses)
      const startOfToday = new Date(
        now.getFullYear(),
        now.getMonth(),
        now.getDate(),
      );

      const weekly = new Array(7).fill(0);
      const monthly = new Array(6).fill(0);

      consultations.forEach((c) => {
        if (!c.created_at) return;
        const date = new Date(c.created_at);
        const dateOnly = new Date(
          date.getFullYear(),
          date.getMonth(),
          date.getDate(),
        );

        const diffDays = Math.floor(
          (startOfToday.getTime() - dateOnly.getTime()) /
            (1000 * 60 * 60 * 24),
        );

        if (diffDays >= 0 && diffDays < 7) {
          // 0 = hace 6 días, 6 = hoy
          weekly[6 - diffDays] += 1;
        }

        const monthDiff =
          (now.getFullYear() - date.getFullYear()) * 12 +
          (now.getMonth() - date.getMonth());

        if (monthDiff >= 0 && monthDiff < 6) {
          // 0 = hace 5 meses, 5 = mes actual
          monthly[5 - monthDiff] += 1;
        }
      });

      setWeeklyActivity(weekly);
      setMonthlyActivity(monthly);

      setRecentConsultations(consultations.slice(0, 5));
    } catch (error) {
      console.error("Error loading dashboard data:", error);
      setWeeklyActivity(new Array(7).fill(0));
      setMonthlyActivity(new Array(6).fill(0));
    }
    setDashboardLoading(false);
  };

  const loadWeatherData = async () => {
    const apiKey = process.env.REACT_APP_WEATHER_API_KEY?.trim();
    if (!apiKey) {
      setWeatherData(null);
      setWeatherLoading(false);
      return;
    }

    setWeatherLoading(true);
    try {
      const lat = 19.4326;
      const lon = -99.1332;
      const response = await fetch(
        `https://api.openweathermap.org/data/2.5/weather?lat=${lat}&lon=${lon}&appid=${apiKey}&units=metric&lang=es`,
      );

      if (response.ok) {
        const data = await response.json();
        setWeatherData(data);
      } else {
        setWeatherData(null);
      }
    } catch {
      setWeatherData(null);
    } finally {
      setWeatherLoading(false);
    }
  };

  const membershipStatus = getMembershipQuota(veterinarian, membershipPackages);

  const handleNewConsultation = () => {
    if (canCreateConsultation(veterinarian, { platformAdmin })) {
      setView("new-consultation");
      return;
    }
    notifyQuotaError(getTrialExhaustedMessage(), () => setView("membership"));
  };

  const vetName = veterinarian?.nombre || "Doctor/a";
  const membershipType = veterinarian?.membership_type?.toLowerCase();
  const accessOptions = { platformAdmin };
  const canUseLab = canAccessFeature(
    veterinarian,
    MEMBERSHIP_FEATURES.medicalImages,
    accessOptions,
  );

  const handleBuyConsultations = async (packageId) => {
    if (!veterinarian?.id) return;
    setBuyingConsultations(true);
    try {
      const response = await fetch(
        `${BACKEND_URL}/api/payments/consultations/checkout/session`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            veterinarian_id: veterinarian.id,
            package_id: packageId,
            origin_url: window.location.origin,
            quantity: 1,
          }),
        },
      );

      if (!response.ok) {
        throw new Error(t("dashLegacy.paymentSessionError"));
      }

      const data = await response.json();
      const creditPkg = DEFAULT_CREDIT_PACKAGES[packageId];
      trackMetaInitiateCheckout({
        packageId,
        value: creditPkg?.price,
        contentCategory: "consultation_credits",
      });
      window.location.href = data.checkout_url;
    } catch (error) {
      console.error("Error:", error);
      notifyError(t("dashLegacy.paymentProcessError"));
    } finally {
      setBuyingConsultations(false);
    }
  };
  const currentHour = new Date().getHours();
  const timeOfDay =
    currentHour < 12 ? "morning" : currentHour < 19 ? "afternoon" : "night";

  const todayLabel = new Date().toLocaleDateString(
    i18n.language?.startsWith("en") ? "en-US" : "es-MX",
    {
      weekday: "long",
      day: "numeric",
      month: "short",
    },
  );

  const shiftLabel =
    currentHour < 12
      ? t("dashLegacy.shiftMorning")
      : currentHour < 19
        ? t("dashLegacy.shiftAfternoon")
        : t("dashLegacy.shiftNight");

  const membershipConsultationsLabel =
    !membershipStatus.maxConsultations ||
    membershipStatus.maxConsultations <= 0
      ? t("dashLegacy.noConsultations")
      : t("dashLegacy.consultationsBalance", {
          current: membershipStatus.consultations,
          max: membershipStatus.maxConsultations,
        });

  const membershipBalancePct =
    membershipStatus.maxConsultations > 0
      ? (membershipStatus.consultations / membershipStatus.maxConsultations) * 100
      : 0;
  const membershipProgressTone =
    membershipBalancePct >= 60 ? "high" : membershipBalancePct >= 25 ? "medium" : "low";

  const followUpCases = recentConsultations.filter(
    (c) => c.status === "in_progress",
  );

  const greetingHour = new Date().getHours();
  const greetingText =
    greetingHour < 12
      ? t("dashLegacy.greetingMorning", { name: vetName })
      : greetingHour < 19
        ? t("dashLegacy.greetingAfternoon", { name: vetName })
        : t("dashLegacy.greetingNight", { name: vetName });
  const GreetingIcon =
    greetingHour < 12 ? Sun : greetingHour < 19 ? CloudSun : Moon;

  const MiniAreaChart = ({ data, id, colorFrom, colorTo, ariaLabel }) => {
    if (!data || data.length === 0) return null;

    const rawMax = Math.max(...data);
    const max = rawMax > 0 ? rawMax : 1;
    const isFlatZero = rawMax === 0;
    const denominator = Math.max(data.length - 1, 1);

    const points = data
      .map((value, index) => {
        const x = (index / denominator) * 100;
        const normalized = isFlatZero ? 0.3 : value / max;
        const y = 90 - normalized * 70;
        return `${x},${y}`;
      })
      .join(" ");

    const areaPoints = `0,100 ${points} 100,100`;

    return (
      <svg
        className="kpi-chart"
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        role="img"
        aria-label={ariaLabel}
      >
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={colorFrom} stopOpacity="0.9" />
            <stop offset="100%" stopColor={colorTo} stopOpacity="0.1" />
          </linearGradient>
        </defs>
        <polygon
          className="kpi-chart-area"
          fill={`url(#${id})`}
          points={areaPoints}
        />
        <polyline
          className="kpi-chart-line"
          fill="none"
          stroke={colorFrom}
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          points={points}
        />
      </svg>
    );
  };

  return (
    <div className={`dashboard-page dashboard-${timeOfDay}${embedded ? " dashboard-embedded" : ""}`}>
      <div className="container">
        {!embedded && (
        <div className="dashboard-header">
          <div className="dashboard-header-row">
            <div className="hero-welcome">
              <div className="hero-greeting">
                <h1>{greetingText}</h1>
                <span className="greeting-icon">
                  <GreetingIcon size={18} aria-hidden />
                </span>
              </div>
              <div className="hero-divider"></div>
              <div className="hero-summary">
                <span className="hero-summary-item">
                  <BarChart3 className="icon" size={16} />
                  {t("dashLegacy.consultationsCount", { count: stats.consultations })}
                </span>
                <span className="hero-summary-divider">•</span>
                <span className={`hero-badge ${membershipType === 'premium' ? 'premium' : 'basic'}`}>
                  {membershipType === 'premium'
                    ? t("dashLegacy.badgePremium")
                    : membershipStatus.status !== t("dashLegacy.noMembershipStatus")
                      ? t("dashLegacy.badgePlan", { status: membershipStatus.status })
                      : t("dashLegacy.badgeNoPlan")}
                </span>
                {weatherData && (
                  <>
                    <span className="hero-summary-divider">•</span>
                    <span className="hero-summary-item">
                      <Thermometer className="icon" size={16} /> {Math.round(weatherData.main.temp)}°C
                    </span>
                  </>
                )}
              </div>
            </div>
            <div
              className="hero-actions dashboard-header-toolbar"
              role="toolbar"
              aria-label={t("dashLegacy.toolbarAria")}
            >
              <button
                type="button"
                onClick={toggleTheme}
                className="icon-btn"
                aria-label={theme === "dark" ? t("dashLegacy.themeLight") : t("dashLegacy.themeDark")}
              >
                {theme === "dark" ? <Sun size={18} aria-hidden /> : <Moon size={18} aria-hidden />}
              </button>
            </div>
          </div>
        </div>
        )}

        {!embedded && (
        <div className="today-summary-panel">
          <div className="today-summary-left">
            <div className="today-title">{t("dashLegacy.todayTitle")}</div>
            <div className="today-subtitle">
              {todayLabel} · {shiftLabel}
            </div>
          </div>
          <div className="today-summary-metrics">
            <button
              type="button"
              className="today-pill today-pill-btn"
              onClick={() => setView("consultation-history")}
            >
              <span className="pill-label">{t("dashLegacy.pillToday")}</span>
              <span className="pill-value">{stats.today || 0}</span>
            </button>
            <button
              type="button"
              className="today-pill today-pill-btn"
              onClick={() => setView("consultation-history")}
            >
              <span className="pill-label">{t("dashLegacy.pillMonth")}</span>
              <span className="pill-value">{stats.thisMonth}</span>
            </button>
            <button
              type="button"
              className="today-pill today-pill-btn"
              onClick={() => setView("membership")}
            >
              <span className="pill-label">{t("dashLegacy.pillMembership")}</span>
              <span className="pill-value">
                {`${membershipStatus.status} · ${membershipConsultationsLabel}`}
              </span>
            </button>
          </div>
        </div>
        )}

        {membershipStatus.trialExhausted && !embedded && (
          <div className="dashboard-trial-banner" role="alert">
            <div className="dashboard-trial-banner-copy">
              <strong>{t("dashLegacy.trialExhaustedTitle")}</strong>
              <p>
                {t("dashLegacy.trialExhaustedBody", { message: getTrialExhaustedMessage() })}
              </p>
            </div>
            <Button type="button" variant="guiaaPrimary" size="sm" onClick={() => setView("membership")}>
              {t("dashLegacy.viewMembershipPlans")}
            </Button>
          </div>
        )}

        <div className={`dashboard-grid${embedded ? " clinic-dashboard-cds-grid clinic-dashboard-cds-grid--slim" : ""}`}>
          {!embedded && (dashboardLoading ? (
            <div className="stats-cards">
              <Card className="stat-card border-0 shadow-none"><div className="skeleton skeleton-text" style={{width:'40%'}}></div><div className="skeleton skeleton-text" style={{width:'20%'}}></div><div className="skeleton skeleton-card"></div></Card>
              <Card className="stat-card border-0 shadow-none"><div className="skeleton skeleton-text" style={{width:'40%'}}></div><div className="skeleton skeleton-text" style={{width:'20%'}}></div><div className="skeleton skeleton-card"></div></Card>
              <Card className="stat-card border-0 shadow-none"><div className="skeleton skeleton-text" style={{width:'40%'}}></div><div className="skeleton skeleton-text" style={{width:'20%'}}></div><div className="skeleton skeleton-card"></div></Card>
            </div>
          ) : (
          <div className="stats-cards">
            <Card className="stat-card border-0 shadow-none" data-tooltip={t("dashLegacy.tipTotal")}>
              <div className="stat-icon"><BarChart3 /></div>
              <div className="stat-content">
                <h3>
                  {stats.consultations}
                  {stats.consultations > 0 && (
                    <span className="trend-indicator up">
                      ↑
                    </span>
                  )}
                </h3>
                <p>{t("dashLegacy.kpiTotal")}</p>
                <MiniAreaChart
                  data={weeklyActivity}
                  id="kpi-weekly-activity"
                  colorFrom="#265B93"
                  colorTo="#d4ebf7"
                  ariaLabel={t("dashLegacy.weeklyAria")}
                />
              </div>
            </Card>

            <Card className="stat-card border-0 shadow-none" data-tooltip={t("dashLegacy.tipMonth")}>
              <div className="stat-icon"><CalendarDays /></div>
              <div className="stat-content">
                <h3>
                  {stats.thisMonth}
                  {stats.thisMonth > 0 && (
                    <span className="trend-indicator up">
                      ↑
                    </span>
                  )}
                </h3>
                <p>{t("dashLegacy.kpiMonth")}</p>
                <MiniAreaChart
                  data={monthlyActivity}
                  id="kpi-monthly-activity"
                  colorFrom="#3d9b8f"
                  colorTo="#c8ebe6"
                  ariaLabel={t("dashLegacy.monthlyAria")}
                />
                <div className={`stat-trend ${stats.thisMonth - stats.lastMonth > 0 ? 'positive' : stats.thisMonth - stats.lastMonth < 0 ? 'negative' : ''}`}>
                  <span className="stat-trend-icon">{stats.thisMonth - stats.lastMonth > 0 ? '▲' : stats.thisMonth - stats.lastMonth < 0 ? '▼' : '•'}</span>
                  <span className="stat-trend-percentage">{t("dashLegacy.vsPrevMonth", { count: Math.abs(stats.thisMonth - stats.lastMonth) })}</span>
                </div>
              </div>
            </Card>

            <Card
              className="stat-card border-0 shadow-none"
              data-tooltip={t("dashLegacy.tipMembership")}
            >
              <div className="stat-icon" aria-hidden><Gem /></div>
              <div className="stat-content">
                <h3>{membershipStatus.consultations}</h3>
                <p>{t("dashLegacy.kpiPlan", { status: membershipStatus.status })}</p>
                {membershipStatus.maxConsultations > 0 && (
                  <div className="membership-progress">
                    <div className="progress-bar" aria-hidden>
                      <div
                        className={`progress-fill progress-fill--${membershipProgressTone}`}
                        style={{
                          width: `${Math.min(membershipBalancePct, 100)}%`,
                        }}
                      />
                    </div>
                    <span className="progress-text">
                      {membershipStatus.consultations}/{membershipStatus.maxConsultations}{" "}
                      {t("dashLegacy.consultationsLeft")}
                    </span>
                  </div>
                )}
                <div className="buy-consultations-label">{t("dashLegacy.reloadConsultations")}</div>
                <div className="buy-consultations-group">
                  <Button
                    type="button"
                    disabled={buyingConsultations}
                    onClick={() => handleBuyConsultations("credits_10")}
                  >
                    {buyingConsultations ? t("dashLegacy.processing") : t("dashLegacy.buy10")}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setView("membership")}
                  >
                    {t("dashLegacy.viewMembershipPlans")}
                  </Button>
                </div>
              </div>
            </Card>

            {weatherLoading && (
              <Card className="stat-card border-0 shadow-none"><div className="skeleton skeleton-card" style={{width:'100%'}}></div></Card>
            )}
            {weatherData && !weatherLoading && (
              <Card className="stat-card border-0 shadow-none" data-tooltip={t("dashLegacy.tipWeather")}>
                <div className="stat-icon">
                  {weatherData.weather[0].main === 'Clear' ? <Sun /> :
                   weatherData.weather[0].main === 'Clouds' ? <Cloud /> :
                   weatherData.weather[0].main === 'Rain' ? <CloudRain /> : <CloudSun />}
                </div>
                <div className="stat-content">
                  <h3>{Math.round(weatherData.main.temp)}°C</h3>
                  <p>{weatherData.weather[0].description}</p>
                </div>
              </Card>
            )}
          </div>
          ))}

          {!embedded && (
          <section className="dashboard-block dashboard-block-actions">
          <div className="quick-actions dashboard-quick-actions">
            <h2>{t("dashLegacy.quickActions")}</h2>
            <div className="action-cards">
              <Card
                role="button"
                tabIndex={0}
                className="action-card cursor-pointer border-0 shadow-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                onClick={handleNewConsultation}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleNewConsultation();
                  }
                }}
              >
                <div className="action-icon"><Plus /></div>
                <h3>{t("dashLegacy.newConsultation")}</h3>
                <p>{t("dashLegacy.newConsultationDesc")}</p>
              </Card>

              <Card
                role="button"
                tabIndex={0}
                className={`action-card expert-feature cursor-pointer border-0 shadow-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2${membershipType !== "premium" ? " premium-locked" : ""}${embedded ? " clinic-dashboard-quick-btn" : ""}`}
                onClick={() => {
                  if (membershipType !== "premium") {
                    setView("membership");
                    return;
                  }
                  openExpertConsultation?.();
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    if (membershipType !== "premium") {
                      setView("membership");
                      return;
                    }
                    openExpertConsultation?.();
                  }
                }}
              >
                <div className="action-icon"><Brain /></div>
                <h3>{t("dashLegacy.expertMode")}</h3>
                <p>
                  {membershipType === "premium"
                    ? t("dashLegacy.expertDesc")
                    : t("dashLegacy.expertLocked")}
                </p>
                <span className={membershipType === "premium" ? "expert-badge" : "premium-badge"}>
                  {membershipType === "premium" ? t("dashLegacy.badgeFast") : t("dashLegacy.badgePremium")}
                </span>
              </Card>

              <Card
                role="button"
                tabIndex={0}
                className={`action-card cursor-pointer border-0 shadow-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2${embedded ? " clinic-dashboard-quick-btn" : ""}`}
                onClick={() => setView("consultation-history")}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setView("consultation-history");
                  }
                }}
              >
                <div className="action-icon"><ClipboardList /></div>
                <h3>{t("dashLegacy.history")}</h3>
                <p>{t("dashLegacy.historyDesc")}</p>
              </Card>

              <Card
                role="button"
                tabIndex={0}
                className={`action-card cursor-pointer border-0 shadow-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2${embedded ? " clinic-dashboard-quick-btn" : ""}${!canUseLab ? " premium-locked" : ""}`}
                onClick={() => {
                  if (!canUseLab) {
                    setView("membership");
                    return;
                  }
                  setView("medical-images");
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    if (!canUseLab) {
                      setView("membership");
                      return;
                    }
                    setView("medical-images");
                  }
                }}
              >
                <div className="action-icon"><FlaskConical /></div>
                <h3>{t("dashLegacy.lab")}</h3>
                <p>
                  {canUseLab
                    ? t("dashLegacy.labDesc")
                    : t("dashLegacy.labLocked")}
                </p>
                <span className={canUseLab ? "expert-badge" : "premium-badge"}>
                  {canUseLab ? t("dashLegacy.badgePdf") : t("dashLegacy.badgePremium")}
                </span>
              </Card>

              <Card
                role="button"
                tabIndex={0}
                className={`action-card cursor-pointer border-0 shadow-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2${embedded ? " clinic-dashboard-quick-btn" : ""}`}
                onClick={() => setView("profile")}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setView("profile");
                  }
                }}
              >
                <div className="action-icon"><User /></div>
                <h3>{t("dashLegacy.profile")}</h3>
                <p>{t("dashLegacy.profileDesc")}</p>
              </Card>

              <Card
                role="button"
                tabIndex={0}
                className={`action-card cursor-pointer border-0 shadow-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2${embedded ? " clinic-dashboard-quick-btn" : ""}`}
                onClick={(e) => {
                  e.preventDefault();
                  setView("membership");
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setView("membership");
                  }
                }}
              >
                <div className="action-icon"><Crown /></div>
                <h3>{t("dashLegacy.membership")}</h3>
                <p>{t("dashLegacy.membershipDesc")}</p>
              </Card>
            </div>
          </div>
          </section>
          )}

          <DashboardActivitySection
            recentConsultations={recentConsultations}
            followUpCases={followUpCases}
            dashboardLoading={dashboardLoading}
            embedded={embedded}
            isPremium={isPremiumMember(veterinarian)}
            setView={setView}
            openConsultation={openConsultation}
            onExpertConsultation={openExpertConsultation}
          />
        </div>
      </div>
      <PrivacyModal isOpen={showPrivacyModal} onAccept={handlePrivacyAccept} />
    </div>
  );
};

const CONSULTATION_CATEGORY_ICONS = {
  perros: "🐕",
  gatos: "🐈",
  conejos: "🐰",
  aves: "🦜",
  hamsters: "🐭",
  cuyos: "🐹",
  hurones: "🦡",
  erizos: "🦔",
  tortugas: "🐢",
  iguanas: "🦎",
  patos_pollos: "🐥",
};

const buildConsultationDataFromForm = (formData) => ({
  fecha: formData.fecha,
  nombre_mascota: formData.nombre_mascota,
  nombre_dueño: formData.nombre_dueño,
  raza: formData.raza,
  mix: formData.mix,
  edad: formData.edad,
  peso: formData.peso,
  condicion_corporal: formData.condicion_corporal,
  sexo: formData.sexo,
  estado_reproductivo: formData.estado_reproductivo,
  vacunas_vigentes: formData.vacunas_vigentes,
  vacunas_cual: formData.vacunas_cual,
  desparasitacion_interna: formData.desparasitacion_interna,
  desparasitacion_interna_cual: formData.desparasitacion_interna_cual,
  desparasitacion_externa: formData.desparasitacion_externa,
  desparasitacion_externa_producto: formData.desparasitacion_externa_producto,
  desparasitacion_externa_fecha: formData.desparasitacion_externa_fecha,
  habitat: formData.habitat,
  zona_geografica: formData.zona_geografica,
  alimentacion_seco: formData.alimentacion_seco,
  alimentacion_humedo: formData.alimentacion_humedo,
  alimentacion_casero: formData.alimentacion_casero,
  alimentacion_frecuencia: formData.alimentacion_frecuencia,
  paseos: formData.paseos,
  paseos_frecuencia: formData.paseos_frecuencia,
  baños_estetica: formData.baños_estetica,
  baños_fecha: formData.baños_fecha,
  cirugias_previas: formData.cirugias_previas,
  cirugias_cual: formData.cirugias_cual,
  aspecto_pelaje: formData.aspecto_pelaje,
  aspecto_piel: formData.aspecto_piel,
  aspecto_oidos: formData.aspecto_oidos,
  aspecto_ojos: formData.aspecto_ojos,
  aspecto_otros: formData.aspecto_otros,
  vomito: formData.vomito,
  vomito_color: formData.vomito_color,
  vomito_aspecto: formData.vomito_aspecto,
  diarrea: formData.diarrea,
  diarrea_color: formData.diarrea_color,
  diarrea_aspecto: formData.diarrea_aspecto,
  orina: formData.orina,
  orina_color: formData.orina_color,
  orina_olor: formData.orina_olor,
  secrecion_nasal: formData.secrecion_nasal,
  secrecion_nasal_color: formData.secrecion_nasal_color,
  secrecion_nasal_aspecto: formData.secrecion_nasal_aspecto,
  secrecion_ocular: formData.secrecion_ocular,
  secrecion_ocular_color: formData.secrecion_ocular_color,
  dientes: formData.dientes,
  dientes_otros: formData.dientes_otros,
  piel_condicion: formData.piel_condicion,
  ultima_comida: formData.ultima_comida,
  ultima_comida_fecha: formData.ultima_comida_fecha,
  liquidos: formData.liquidos,
  liquidos_cantidad: formData.liquidos_cantidad,
  actividad_general: formData.actividad_general,
  medicamentos: formData.medicamentos,
  medicamentos_cual: formData.medicamentos_cual,
});

const normalizeStringList = (value) => {
  if (value == null || value === "") return null;
  if (!Array.isArray(value)) return null;
  const items = value
    .map((item) => {
      if (typeof item === "string") return item.trim();
      if (item && typeof item === "object") {
        return String(item.url || item.name || item.path || "").trim();
      }
      return item == null ? "" : String(item).trim();
    })
    .filter(Boolean);
  return items.length ? items : null;
};

const sanitizeConsultationFormData = (formData) => {
  const clean = {};
  Object.entries(formData || {}).forEach(([key, value]) => {
    if (value === undefined) return;
    if (key === "imagenes_videos") return;
    if (
      value === null ||
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
    ) {
      clean[key] = value;
      return;
    }
    if (Array.isArray(value)) {
      clean[key] = value.map((item) =>
        typeof item === "string" ? item : JSON.stringify(item),
      );
      return;
    }
    clean[key] = String(value);
  });
  return clean;
};

// New Consultation Component
const NewConsultation = ({
  setView,
  existingConsultationId,
  entryMode = "standard",
  clinicalContext = null,
  onClinicalContextChange,
}) => {
  const { t } = useTranslation("clinic");
  const { t: tSpecies } = useTranslation("speciesForms");
  const navigate = useNavigate();
  const { veterinarian, platformAdmin, refreshProfile } = useVet();
  const isExpertMode = entryMode === "expert";
  const isFirstTrialConsultation = isAwaitingFirstTrialConsultation(veterinarian, { platformAdmin });
  const [step, setStep] = useState(isExpertMode && !existingConsultationId ? 2 : 1);

  useEffect(() => {
    if (existingConsultationId) return;
    trackProductEvent("consultation_form_viewed", {
      first_trial_consultation: isFirstTrialConsultation,
      mode: entryMode,
    });
  }, [existingConsultationId]);
  // Estado inicial: solo perros y gatos (membresía básica)
  // El backend agregará más categorías si el usuario tiene membresía premium
  const [categories, setCategories] = useState({
    perros: { id: "perros", name: "Perros", icon: "🐕" },
    gatos: { id: "gatos", name: "Gatos", icon: "🐈" },
  });
  const [selectedCategory, setSelectedCategory] = useState("");
  const [consultationId, setConsultationId] = useState(null);
  const [loading, setLoading] = useState(false);
  const [info, setInfo] = useState(
    isExpertMode && !existingConsultationId
      ? t("consultation.expertBanner")
      : "",
  );
  const [pending2FA, setPending2FA] = useState(false);
  const [twoFactorCode, setTwoFactorCode] = useState("");
  const [challengeNonce, setChallengeNonce] = useState(null);

  // Form data for all steps
  const [formData, setFormData] = useState({
    // Step 1: Complete pet information
    fecha: new Date().toISOString().split("T")[0],
    nombre_mascota: "",
    nombre_dueño: "",
    raza: "",
    mix: "",
    edad: "",
    peso: "",
    condicion_corporal: "3",
    sexo: "",
    estado_reproductivo: "",
    vacunas_vigentes: "",
    vacunas_cual: "",
    desparasitacion_interna: "",
    desparasitacion_interna_cual: "",
    desparasitacion_externa: "",
    desparasitacion_externa_producto: "",
    desparasitacion_externa_fecha: "",
    habitat: "",
    zona_geografica: "",
    alimentacion_seco: "",
    alimentacion_humedo: "",
    alimentacion_casero: "",
    alimentacion_frecuencia: "",
    paseos: "",
    paseos_frecuencia: "",
    baños_estetica: "",
    baños_fecha: "",
    cirugias_previas: "",
    cirugias_cual: "",
    aspecto_pelaje: "",
    aspecto_piel: "",
    aspecto_oidos: "",
    aspecto_ojos: "",
    aspecto_otros: "",

    // Historial reportado
    vomito: "NO",
    vomito_color: "",
    vomito_aspecto: "",
    diarrea: "NO",
    diarrea_color: "",
    diarrea_aspecto: "",
    orina: "NO",
    orina_color: "",
    orina_olor: "",
    secrecion_nasal: "NO",
    secrecion_nasal_color: "",
    secrecion_nasal_aspecto: "",
    secrecion_ocular: "NO",
    secrecion_ocular_color: "",
    dientes: "limpios",
    dientes_otros: "",
    piel_condicion: "normal",
    ultima_comida: "",
    ultima_comida_fecha: "",
    liquidos: "",
    liquidos_cantidad: "",
    actividad_general: "ACTIVO",
    medicamentos: "NO",
    medicamentos_cual: "",

    // Stage 2: Detailed patient information
    detalle_paciente: "",
  });

  const [aiAnalysis, setAiAnalysis] = useState(null);
  const [loadingExisting, setLoadingExisting] = useState(false);
  const [rating, setRating] = useState(null);
  const [savingRating, setSavingRating] = useState(false);
  const [ratingSaved, setRatingSaved] = useState(false);

  const safeReadJson = async (response) => {
    const text = await response.text();
    if (!text) {
      return { data: null, text: "" };
    }
    try {
      return { data: JSON.parse(text), text };
    } catch (e) {
      return { data: null, text };
    }
  };

  useEffect(() => {
    loadCategories();
  }, [veterinarian?.id, veterinarian?.membership_type]);

  useEffect(() => {
    if (!clinicalContext?.patientId || existingConsultationId || !veterinarian?.id) {
      if (!clinicalContext?.patient || existingConsultationId) return;
      const p = clinicalContext.patient;
      const owner = p.clients || {};
      setFormData((prev) => ({
        ...prev,
        nombre_mascota: p.name || prev.nombre_mascota,
        nombre_dueño: owner.name || prev.nombre_dueño,
        raza: p.breed || prev.raza,
        sexo: normalizePetSex(p.sex) || prev.sexo,
        peso: p.weight_kg != null ? String(p.weight_kg) : prev.peso,
      }));
      if (p.species) setSelectedCategory(p.species);
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const data = await fetchPatient(veterinarian.id, clinicalContext.patientId);
        if (cancelled) return;
        const patient = data?.patient || clinicalContext.patient;
        const lastConsultation = (data?.consultations || [])[0] || null;
        const hydrated = hydrateFormDataFromChart(
          patient?.species || selectedCategory,
          patient?.clinical_chart,
          patient,
          lastConsultation,
        );
        setFormData((prev) => ({
          ...prev,
          ...hydrated,
          sexo: normalizePetSex(hydrated.sexo || patient?.sex) || prev.sexo,
        }));
        const chartCategory =
          patient?.clinical_chart?.form_category || patient?.species;
        if (chartCategory) setSelectedCategory(chartCategory);
      } catch {
        const p = clinicalContext.patient;
        if (!p || cancelled) return;
        const owner = p.clients || {};
        setFormData((prev) => ({
          ...prev,
          nombre_mascota: p.name || prev.nombre_mascota,
          nombre_dueño: owner.name || prev.nombre_dueño,
          raza: p.breed || prev.raza,
          sexo: normalizePetSex(p.sex) || prev.sexo,
          peso: p.weight_kg != null ? String(p.weight_kg) : prev.peso,
        }));
        if (p.species) setSelectedCategory(p.species);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [clinicalContext, existingConsultationId, veterinarian?.id]);

  // Load existing consultation if ID is provided
  useEffect(() => {
    if (existingConsultationId) {
      loadExistingConsultation(existingConsultationId);
    }
  }, [existingConsultationId]);

  const shouldRedirectToMembership = (status, errorDetail) =>
    status === 403 &&
    (errorDetail.includes("agotado") ||
      errorDetail.includes("exhausted") ||
      errorDetail.includes("consultas de prueba") ||
      errorDetail.includes("trial consultation") ||
      errorDetail.includes("consultas gratuitas") ||
      errorDetail.includes("free consultation") ||
      errorDetail.includes("membresía activa") ||
      errorDetail.includes("active membership") ||
      errorDetail.includes("TRIAL_EXHAUSTED"));

  const createStageOneConsultation = async () => {
    const apiBase = getBackendUrl();
    let response;
    try {
      response = await fetchWithTimeout(
        `${apiBase}/api/consultations`,
        {
          method: "POST",
          headers: getAuthHeaders(veterinarian.id),
          body: JSON.stringify({
            veterinarian_id: veterinarian.id,
            category: selectedCategory,
            consultation_data: buildConsultationDataFromForm(formData),
            patient_id: clinicalContext?.patientId || null,
            client_id: clinicalContext?.clientId || null,
            appointment_id: clinicalContext?.appointmentId || null,
          }),
        },
        { timeoutMs: 45000, retries: 2 },
      );
    } catch (err) {
      throw new Error(friendlyFetchError(err, apiBase));
    }

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const errorDetail = friendlyDatabaseError(
        errorData.detail,
        t("loginErrors.serverError", { status: response.status }),
      );
      if (shouldRedirectToMembership(response.status, errorDetail)) {
        notifyQuotaError(errorDetail, () => setView("membership"));
        return null;
      }
      throw new Error(errorDetail);
    }

    return response.json();
  };

  const syncProfileAfterConsultation = async () => {
    try {
      await refreshProfile?.();
    } catch {
      /* ignore */
    }
  };

  const renderCategorySelector = (titleKey = "categoryTitle") => {
    const speciesCount = Object.keys(categories).length;
    const heading = tSpecies(titleKey);
    return (
      <div className="form-section category-selector-wrap">
        <div className="category-selector-head">
          <h3>{heading}</h3>
        </div>
        <div className="category-selector-panel">
          <div
            className="category-grid category-grid--chips"
            role="listbox"
            aria-label={tSpecies("categoryAria", { count: speciesCount })}
          >
            {Object.entries(categories).map(([key, category]) => (
              <div
                key={key}
                role="option"
                aria-selected={selectedCategory === key}
                className={`category-card category-card--chip ${selectedCategory === key ? "selected" : ""}`}
                onClick={() => setSelectedCategory(key)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setSelectedCategory(key);
                  }
                }}
                tabIndex={0}
              >
                <span className="category-icon" aria-hidden>
                  {CONSULTATION_CATEGORY_ICONS[key] || "🐾"}
                </span>
                <span className="category-label">
                  {tSpecies(`categories.${key}`, { defaultValue: category.name })}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  };

  const loadExistingConsultation = async (id) => {
    setLoadingExisting(true);
    notifyError("");
    try {
      const response = await fetch(`${BACKEND_URL}/api/consultation/${id}`, {
        headers: getAuthHeaders(veterinarian?.id),
      });
      if (response.ok) {
        const { data: consultation, text } = await safeReadJson(response);
        if (!consultation) {
          throw new Error(text || t("loginErrors.invalidServerResponseStatus", { status: response.status }));
        }
        
        // Set consultation ID
        setConsultationId(consultation.id);
        setSelectedCategory(consultation.category);

        const linkedPatientId = consultation.patient_id || null;
        const linkedClientId = consultation.client_id || null;
        if (linkedPatientId && onClinicalContextChange) {
          onClinicalContextChange({
            patientId: linkedPatientId,
            clientId: linkedClientId,
            patient: clinicalContext?.patientId === linkedPatientId ? clinicalContext.patient : null,
          });
        }
        
        // Extraer datos del payload si existe
        const payload = consultation.payload || {};
        const formDataFromPayload = payload.form_data || {};
        
        // Populate form data
        setFormData(prev => ({
          ...prev,
          fecha: consultation.fecha || formDataFromPayload.fecha || prev.fecha,
          nombre_mascota: consultation.nombre_mascota || formDataFromPayload.nombre_mascota || "",
          nombre_dueño: consultation.nombre_dueño || formDataFromPayload.nombre_dueño || "",
          raza: consultation.raza || formDataFromPayload.raza || "",
          mix: consultation.mix || formDataFromPayload.mix || "",
          edad: consultation.edad || formDataFromPayload.edad || "",
          peso: consultation.peso || formDataFromPayload.peso || "",
          condicion_corporal: consultation.condicion_corporal || formDataFromPayload.condicion_corporal || "3",
          sexo: normalizePetSex(consultation.sexo || formDataFromPayload.sexo) || "",
          estado_reproductivo: consultation.estado_reproductivo || formDataFromPayload.estado_reproductivo || "",
          vacunas_vigentes: consultation.vacunas_vigentes || formDataFromPayload.vacunas_vigentes || "",
          vacunas_cual: consultation.vacunas_cual || formDataFromPayload.vacunas_cual || "",
          desparasitacion_interna: consultation.desparasitacion_interna || formDataFromPayload.desparasitacion_interna || "",
          desparasitacion_interna_cual: consultation.desparasitacion_interna_cual || formDataFromPayload.desparasitacion_interna_cual || "",
          desparasitacion_externa: consultation.desparasitacion_externa || formDataFromPayload.desparasitacion_externa || "",
          desparasitacion_externa_producto: consultation.desparasitacion_externa_producto || formDataFromPayload.desparasitacion_externa_producto || "",
          desparasitacion_externa_fecha: consultation.desparasitacion_externa_fecha || formDataFromPayload.desparasitacion_externa_fecha || "",
          habitat: consultation.habitat || formDataFromPayload.habitat || "",
          zona_geografica: consultation.zona_geografica || formDataFromPayload.zona_geografica || "",
          detalle_paciente: consultation.detalle_paciente || payload.detalle_paciente || "",
          // Campos adicionales del paso 2 (observaciones clínicas)
          parametros_vitales: consultation.parametros_vitales || payload.parametros_vitales || "",
          imagenes_videos: consultation.imagenes_videos || payload.imagenes_videos || [],
          laboratorio_estudios: consultation.laboratorio_estudios || payload.laboratorio_estudios || "",
          ambiente_manejo: consultation.ambiente_manejo || payload.ambiente_manejo || "",
          notas_adicionales: consultation.notas_adicionales || payload.notas_adicionales || "",
        }));
        
        // Set AI analysis if exists
        if (consultation.analysis || consultation.ai_analysis) {
          setAiAnalysis(cleanClinicalDisplayText(consultation.analysis || consultation.ai_analysis));
        }

        if (consultation.rating) {
          setRating(consultation.rating);
          setRatingSaved(true);
        }
        
        // Determine which step to show based on status
        if (consultation.status === "completed" && (consultation.analysis || consultation.ai_analysis)) {
          setStep(3); // Show results
        } else if (consultation.status === "in_progress" || consultation.detalle_paciente) {
          setStep(2); // Show step 2
        } else {
          setStep(2); // Draft - go to step 2 to continue
        }
      } else {
        const { data: errorData, text } = await safeReadJson(response);
        console.error('Error response:', response.status, errorData || text);
        notifyError(
          friendlyDatabaseError(
            errorData?.detail,
            text || t("consultation.loadErrorStatus", { status: response.status }),
          ),
        );
      }
    } catch (error) {
      console.error("Error loading consultation:", error);
      notifyError(t("consultation.loadErrorDetail", { message: error.message }));
    } finally {
      setLoadingExisting(false);
    }
  };

  const loadCategories = async () => {
    // Categorías por defecto como fallback
    // Fallback: solo perros y gatos (seguro para membresía básica)
    const defaultCategories = {
      perros: { id: "perros", name: "Perros", icon: "🐕" },
      gatos: { id: "gatos", name: "Gatos", icon: "🐈" },
    };

    try {
      const response = await fetchWithTimeout(
        `${getBackendUrl()}/api/animal-categories`,
        {
          headers: getAuthHeaders(veterinarian?.id),
        },
        { timeoutMs: 30000, retries: 2 },
      );
      if (response.ok) {
        const data = await response.json();
        const normalized = {};

        const rawCategories = data.categories || [];

        if (Array.isArray(rawCategories)) {
          rawCategories.forEach((cat) => {
            if (cat.id) {
              normalized[cat.id] = cat;
            }
          });
        } else {
          Object.entries(rawCategories).forEach(([id, cat]) => {
            if (id) {
              normalized[id] = { id, ...cat };
            }
          });
        }

        // Ya no agregamos categorías extra - el backend filtra según membresía
        setCategories(Object.keys(normalized).length > 0 ? normalized : defaultCategories);
      } else {
        setCategories(defaultCategories);
      }
    } catch (error) {
      console.error("Error loading categories:", error);
      setCategories(defaultCategories);
    }
  };

  // Función para renderizar el formulario correcto según la categoría
  const renderSpeciesForm = () => {
    if (!selectedCategory) {
      return (
        <div className="form-section">
          <p className="info-message">
            {t("legacyAnimalForm.selectCategoryRequired")}
          </p>
        </div>
      );
    }

    return (
      <LazySpeciesForm
        category={selectedCategory}
        formData={formData}
        setFormData={setFormData}
        unknownMessage={
          <p className="info-message">{t("legacyAnimalForm.unknownCategory")}</p>
        }
      />
    );
  };

  const handleSubmitStep1 = async (e) => {
    e.preventDefault();
    notifyError("");
    setInfo("");

    const missingFields = missingEssentialConsultationFields(formData);
    if (missingFields.length > 0) {
      const labels = missingFields.map((fieldId) =>
        String(tSpecies(`fields.${fieldId}`, { defaultValue: fieldId })).replace(/\s*\*\s*$/, ""),
      );
      notifyError(t("consultation.missingEssentials", { fields: labels.join(", ") }));
      trackProductEvent("consultation_step1_blocked", {
        category: selectedCategory,
        missing_fields: missingFields,
      });
      return;
    }

    setLoading(true);
    try {
      if (consultationId) {
        const apiBase = getBackendUrl();
        let resp;
        try {
          resp = await fetchWithTimeout(
            `${apiBase}/api/consultations/${consultationId}/payload`,
            {
              method: "PUT",
              headers: getAuthHeaders(veterinarian.id),
              body: JSON.stringify({
                category: selectedCategory,
                form_data: sanitizeConsultationFormData(formData),
              }),
            },
            { timeoutMs: 45000, retries: 2 },
          );
        } catch (err) {
          throw new Error(friendlyFetchError(err, apiBase));
        }
        if (!resp.ok) {
          const { data: errorData, text } = await safeReadJson(resp);
          throw new Error(
            friendlyDatabaseError(
              errorData?.detail,
              text || t("consultation.updateError", { status: resp.status }),
            ),
          );
        }
        setStep(2);
        if (isExpertMode) {
          setInfo(t("consultation.petDataSavedExpert"));
        }
        return;
      }

      const data = await createStageOneConsultation();
      if (!data) {
        trackProductEvent("consultation_draft_blocked", { category: selectedCategory });
        return;
      }
      trackProductEvent("consultation_draft_created", {
        category: selectedCategory,
        first_trial_consultation: isFirstTrialConsultation,
      });
      setConsultationId(data.id);
      await syncProfileAfterConsultation();
      setStep(2);
    } catch (err) {
      trackProductEvent("consultation_draft_failed", {
        category: selectedCategory,
        error: String(err?.message || "").slice(0, 200),
      });
      notifyError(err.message || t("consultation.createError"));
    } finally {
      setLoading(false);
    }
  };

  const handleSubmitStep2 = async (e) => {
    e.preventDefault();
    setLoading(true);
    notifyError("");
    setInfo("");

    try {
      let activeConsultationId = consultationId;
      if (!activeConsultationId) {
        if (!selectedCategory) {
          throw new Error(t("consultation.selectSpeciesRequired"));
        }
        const created = await createStageOneConsultation();
        if (!created) return;
        activeConsultationId = created.id;
        setConsultationId(created.id);
        await syncProfileAfterConsultation();
      }

      const payloadUpdates = {
        category: selectedCategory,
        form_data: sanitizeConsultationFormData(formData),
        detalle_paciente: formData.detalle_paciente,
        status: "in_progress",
        // Campos adicionales del paso 2 (observaciones clínicas)
        parametros_vitales: formData.parametros_vitales || null,
        imagenes_videos: normalizeStringList(formData.imagenes_videos),
        laboratorio_estudios: formData.laboratorio_estudios || null,
        ambiente_manejo: formData.ambiente_manejo || null,
        notas_adicionales: formData.notas_adicionales || null,
      };
      // Actualizar vía backend (evita errores "Failed to fetch" por Supabase directo)
      const apiBase = getBackendUrl();
      let resp;
      try {
        resp = await fetchWithTimeout(
          `${apiBase}/api/consultations/${activeConsultationId}/payload`,
          {
            method: "PUT",
            headers: getAuthHeaders(veterinarian.id),
            body: JSON.stringify(payloadUpdates),
          },
          { timeoutMs: 45000, retries: 2 },
        );
      } catch (err) {
        throw new Error(friendlyFetchError(err, apiBase));
      }
      if (!resp.ok) {
        const { data: errorData, text } = await safeReadJson(resp);
        throw new Error(
          friendlyDatabaseError(
            errorData?.detail,
            text || t("consultation.updateError", { status: resp.status }),
          ),
        );
      }

      trackProductEvent("consultation_reason_saved", {
        category: selectedCategory,
        first_trial_consultation: isFirstTrialConsultation,
      });
      setStep(3);
      setInfo(
        isExpertMode
          ? t("consultation.reasonSavedExpert")
          : t("consultation.observationsSaved"),
      );
      if (clinicalContext?.patientId) {
        notifySuccess(t("patientChart.chartSynced"));
      }
    } catch (err) {
      notifyError(err?.message || t("consultation.saveObservationsError"));
    } finally {
      setLoading(false);
    }
  };

  const handleSetRating = async (value) => {
    if (!consultationId || savingRating) return;

    setRating(value);
    setSavingRating(true);
    setRatingSaved(false);
    notifyError("");

    try {
      const response = await fetch(
        `${BACKEND_URL}/api/consultations/${consultationId}/rating`,
        {
          method: "PUT",
          headers: getAuthHeaders(veterinarian?.id),
          body: JSON.stringify({ rating: value }),
        },
      );
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(
          friendlyDatabaseError(errorData.detail, t("consultation.ratingSaveError")),
        );
      }

      setRatingSaved(true);
    } catch (err) {
      notifyError(err.message || t("consultation.ratingSaveError"));
      setRatingSaved(false);
    } finally {
      setSavingRating(false);
    }
  };

  const handleAIAnalysis = async () => {
    if (!consultationId) {
      notifyError(t("consultation.noConsultationSelected"));
      return;
    }

    // Verificar membresía Premium o trial (síntesis CDS L5)
    if (!canAccessFeature(veterinarian, MEMBERSHIP_FEATURES.advancedAnalysis, { platformAdmin })) {
      const membershipType = veterinarian?.membership_type?.toLowerCase();
      let planName = t("consultation.noMembership");
      if (membershipType) {
        planName = membershipType.charAt(0).toUpperCase() + membershipType.slice(1);
      }

      notifyQuotaError(
        t("consultation.l5PremiumWithPlan", { plan: planName }),
        () => setView("membership"),
      );
      return;
    }

    setLoading(true);
    notifyError("");
    const analysisStartedAt = Date.now();
    const analysisEventProps = {
      category: selectedCategory,
      first_trial_consultation: isFirstTrialConsultation,
    };
    trackProductEvent("consultation_analysis_requested", analysisEventProps);

    const apiBase = getBackendUrl();
    try {
      let response;
      try {
        // Claude 5.5 puede tardar 30–90s; timeout largo + 1 reintento en 502/503/504.
        response = await fetchWithTimeout(
          `${apiBase}/api/consultations/${consultationId}/analyze`,
          {
            method: "POST",
            headers: getAuthHeaders(veterinarian?.id),
          },
          { timeoutMs: 180000, retries: 1, retryStatuses: [502, 503, 504] },
        );
      } catch (err) {
        const wrapped = new Error(friendlyFetchError(err, apiBase));
        wrapped.status = err?.status;
        throw wrapped;
      }

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        const error = new Error(
          friendlyDatabaseError(errorData.detail, t("consultation.analysisError")),
        );
        error.status = response.status;
        throw error;
      }

      const result = await response.json();
      trackProductEvent("consultation_analysis_succeeded", {
        ...analysisEventProps,
        duration_ms: Date.now() - analysisStartedAt,
      });
      setAiAnalysis(cleanClinicalDisplayText(result.analysis));
      await refreshProfile?.();
      if (clinicalContext?.patientId) {
        notifySuccess(t("patientChart.chartSynced"));
      }
    } catch (err) {
      trackProductEvent("consultation_analysis_failed", {
        ...analysisEventProps,
        status: err?.status,
        duration_ms: Date.now() - analysisStartedAt,
        error: String(err?.message || "").slice(0, 200),
      });
      notifyError(err.message || t("consultation.analysisError"));
    } finally {
      setLoading(false);
    }
  };

  const steps = [
    { number: 1, label: t("consultation.stepData"), icon: "🐾" },
    { number: 2, label: t("consultation.stepReason"), icon: "📝" },
    { number: 3, label: t("consultation.stepDiagnosis"), icon: "🔬" },
  ];

  const renderStepper = (currentStep) => (
    <div className="step-indicator">
      <div className="step-progress-line" style={{ width: `${(currentStep - 1) * 50}%` }}></div>
      {steps.map((s) => (
        <div
          key={s.number}
          className={`step${currentStep === s.number ? " active" : ""}${currentStep > s.number ? " completed" : ""}`}
        >
          <div className="step-icon-wrapper" aria-hidden>
            {currentStep > s.number ? <span className="check-icon">✓</span> : s.icon}
          </div>
          <div className="step-label">{s.label}</div>
        </div>
      ))}
    </div>
  );

  const renderConsultationContextBar = (currentStep) => {
    const speciesName = selectedCategory
      ? categories[selectedCategory]?.name
      : t("consultation.noSpecies");
    const petLabel = formData.nombre_mascota?.trim() || t("consultation.unnamedPet");
    return (
      <div className="consultation-mobile-context">
        <div className="consultation-mobile-context-row">
          <span className="consultation-mobile-context-label">
            {t("consultation.stepOf", { step: currentStep })}
          </span>
          <span className="consultation-mobile-context-meta">
            {petLabel} · {speciesName}
          </span>
        </div>
        <div
          className="consultation-mobile-context-track"
          role="progressbar"
          aria-valuenow={currentStep}
          aria-valuemin={1}
          aria-valuemax={3}
          aria-label={t("consultation.progressAria", { step: currentStep })}
        >
          <div
            className="consultation-mobile-context-fill"
            style={{ width: `${(currentStep / 3) * 100}%` }}
          />
        </div>
      </div>
    );
  };

  if (isExpertMode && !isPremiumMember(veterinarian)) {
    return (
      <div className="consultation-page">
        <div className="container">
          <div className="premium-required">
            <div className="premium-icon" aria-hidden>
              <Lock size={28} strokeWidth={1.75} />
            </div>
            <h2>{t("consultation.expertPremiumTitle")}</h2>
            <p>
              {t("consultation.expertPremiumBody")}
            </p>
            <Button type="button" onClick={() => setView("membership")}>
              {t("consultation.viewPremiumPlans")}
            </Button>
          </div>
        </div>
      </div>
    );
  }

  if (
    !existingConsultationId &&
    !canCreateConsultation(veterinarian, { platformAdmin })
  ) {
    return (
      <div className="consultation-page">
        <div className="container">
          <div className="premium-required">
            <div className="premium-icon" aria-hidden>
              <Lock size={28} strokeWidth={1.75} />
            </div>
            <h2>{t("consultation.trialTitle")}</h2>
            <p>{getTrialExhaustedMessage()}</p>
            <Button type="button" onClick={() => setView("membership")}>
              {t("consultation.viewMembership")}
            </Button>
          </div>
        </div>
      </div>
    );
  }

  if (step === 1) {
    return (
      <div className="consultation-page">
        
        <div className="page-title-header">
          <div className="container">
            <div className="page-title-content">
              <div className="page-title-icon" aria-hidden>
                <Stethoscope size={26} strokeWidth={1.75} />
              </div>
              <div className="page-title-text">
                <div className="clinic-page-title-row">
                  <h1>
                    {isExpertMode
                      ? t("consultation.titleExpert")
                      : t("consultation.title")}
                  </h1>
                  <ModuleHelpTip topicId="diagnosis" setView={setView} />
                </div>
                <p>
                  {isExpertMode
                    ? t("consultation.leadExpert")
                    : t("consultation.lead")}
                </p>
              </div>
            </div>
          </div>
        </div>

        <div className="container">
          {info && (
            <div className="info-message info-message--spaced">
              {info}
            </div>
          )}

          <div className="consultation-layout">
            <div className="consultation-main">
              <div className="consultation-form-container">
                {renderStepper(1)}
                {renderConsultationContextBar(1)}

                <form onSubmit={handleSubmitStep1} className="consultation-form" noValidate>
                  {!existingConsultationId && onClinicalContextChange && (
                    <PatientSelector
                      value={clinicalContext?.patientId}
                      onChange={(ctx) => onClinicalContextChange(ctx)}
                    />
                  )}
                  {clinicalContext?.patientId && !existingConsultationId && (
                    <PatientAntecedents
                      veterinarianId={veterinarian?.id}
                      patientId={clinicalContext.patientId}
                      patient={clinicalContext.patient}
                      onOpenPatientChart={(id) => navigate(`/app/pacientes/${id}`)}
                    />
                  )}
                  {renderCategorySelector()}

                  {selectedCategory === "perros" && !isExpertMode && !isFirstTrialConsultation && (
                    <PlumitasVoiceGuide
                      veterinarianId={veterinarian?.id}
                      category="perros"
                      formData={formData}
                      setFormData={setFormData}
                      enabled={Boolean(veterinarian?.id)}
                    />
                  )}

                  {/* Renderizar el formulario específico según la categoría seleccionada */}
                  {renderSpeciesForm()}

                  <div className="form-actions">
                    <Button
                      type="button"
                      variant="guiaaSoft"
                      size="consult"
                      className="min-w-[140px]"
                      onClick={() => (isExpertMode ? setStep(2) : setView("dashboard"))}
                    >
                      {isExpertMode ? t("consultation.backToReason") : t("consultation.cancel")}
                    </Button>
                    <Button
                      type="submit"
                      variant="guiaaPrimary"
                      size="consult"
                      disabled={loading || !selectedCategory}
                      className="group min-w-[140px] gap-2"
                    >
                      {loading
                        ? t("consultation.saving")
                        : isExpertMode
                          ? t("consultation.saveAndBack")
                          : t("consultation.continueStep2")}
                      {!loading && <span className="transition-transform group-hover:translate-x-1">→</span>}
                    </Button>
                  </div>
                </form>
              </div>
            </div>

            <aside className="consultation-sidebar">
              <div className="sidebar-section">
                <div className="sidebar-label">{t("consultation.pet")}</div>
                <div className="sidebar-value">
                  {formData.nombre_mascota || t("consultation.noName")}
                </div>
              </div>
              
              <div className="sidebar-section">
                <div className="sidebar-label">{t("consultation.species")}</div>
                <div className="sidebar-value">
                  {selectedCategory ? categories[selectedCategory]?.name : t("consultation.select")}
                </div>
              </div>

              <div className="sidebar-section">
                <div className="sidebar-label">{t("consultation.progress13")}</div>
                <div className="sidebar-progress-container">
                  <div className="sidebar-progress-bar" style={{ width: '33%' }}></div>
                </div>
              </div>

              <div className="sidebar-section mt-8 border-t border-border pt-6">
                <Button
                  type="button"
                  variant="secondary"
                  className="w-full text-sm"
                  onClick={() => setView("dashboard")}
                >
                  {t("consultation.saveDraft")}
                </Button>
              </div>
            </aside>
          </div>
        </div>
      </div>
    );
  }

  if (step === 2) {
    return (
      <div className="consultation-page">
        
        <div className="page-title-header">
          <div className="container">
            <div className="page-title-content">
              <div className="page-title-icon" aria-hidden>
                <ClipboardList size={26} strokeWidth={1.75} />
              </div>
              <div className="page-title-text">
                <div className="clinic-page-title-row">
                  <h1>
                    {isExpertMode
                      ? t("consultation.expertTitle")
                      : t("consultation.reasonTitle")}
                  </h1>
                  <ModuleHelpTip topicId="diagnosis" setView={setView} />
                </div>
                <p>
                  {isExpertMode
                    ? t("consultation.expertLead")
                    : t("consultation.reasonLead")}
                </p>
              </div>
            </div>
          </div>
        </div>

        <div className="container">
          {info && (
            <div className="info-message info-message--spaced">
              {info}
            </div>
          )}

          <div className="consultation-form-container">
            {renderStepper(2)}
            {renderConsultationContextBar(2)}

            <form onSubmit={handleSubmitStep2} className="consultation-form">
              {isExpertMode && renderCategorySelector("speciesTitle")}
              <div className="form-section">
                <h3>{t("consultation.petDetailTitle")}</h3>
                <div className="form-group">
                  <label>
                    {t("consultation.detailLabel")}
                  </label>
                  <Textarea
                    required
                    rows={20}
                    value={formData.detalle_paciente}
                    onChange={(e) =>
                      setFormData({
                        ...formData,
                        detalle_paciente: e.target.value,
                      })
                    }
                    placeholder={t("consultation.detailPlaceholder")}
                    className="min-h-[400px] resize-y p-5 text-base leading-relaxed"
                  />
                </div>
              </div>

              <div className="form-actions">
                <Button
                  type="button"
                  variant="guiaaSoft"
                  size="consult"
                  className="mr-auto min-w-[140px]"
                  onClick={() => setStep(1)}
                >
                  {isExpertMode
                    ? t("consultation.backExpert")
                    : t("consultation.back")}
                </Button>
                <Button
                  type="submit"
                  variant="guiaaPrimary"
                  size="consult"
                  disabled={loading || (isExpertMode && !selectedCategory)}
                  className="group min-w-[140px] gap-2"
                >
                  {loading ? t("consultation.saving") : t("consultation.continueAnalysis")}
                  {!loading && <span className="transition-transform group-hover:translate-x-1">→</span>}
                </Button>
              </div>
            </form>
          </div>
        </div>
      </div>
    );
  }

  if (step === 3) {
    return (
      <div className="consultation-page">
        
        <div className="page-title-header">
          <div className="container">
            <div className="page-title-content">
              <div className="page-title-icon" aria-hidden>
                <Microscope size={26} strokeWidth={1.75} />
              </div>
              <div className="page-title-text">
                <div className="clinic-page-title-row">
                  <h1>{t("consultation.analysisTitle")}</h1>
                  <ModuleHelpTip topicId="diagnosis" setView={setView} />
                </div>
                <p>{t("consultation.analysisLead")}</p>
              </div>
            </div>
          </div>
        </div>

        <div className="container">
          {info && (
            <div className="info-message info-message--spaced">
              {info}
              {isExpertMode && (
                <div className="info-message-expert-action">
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    className="min-h-11"
                    onClick={() => setStep(1)}
                  >
                    {t("consultation.completePet")}
                  </Button>
                </div>
              )}
            </div>
          )}

          <div className="consultation-form-container">
            {renderStepper(3)}
            {renderConsultationContextBar(3)}

            <div className="diagnosis-results">
              {!aiAnalysis ? (
                <div className="analysis-prompt">
                  <div className="analysis-icon">📋</div>
                  <h3>{t("consultation.readyTitle")}</h3>
                  <p>
                    {t("consultation.readyLead", {
                      species:
                        tSpecies(`categories.${selectedCategory}`, {
                          defaultValue: categories[selectedCategory]?.name || "",
                        }) || "",
                    })}
                  </p>
                  <ul>
                    <li>{t("consultation.readyItemAnalysis")}</li>
                    <li>{t("consultation.readyItemPlan")}</li>
                    <li>{t("consultation.readyItemStudies")}</li>
                    <li>{t("consultation.readyItemPrognosis")}</li>
                    <li>{t("consultation.readyItemRefs")}</li>
                  </ul>

                  {(veterinarian?.membership_type?.toLowerCase() === "premium" || 
                    (veterinarian?.consultations_remaining || 0) > 0) ? (
                    <div>
                    <Button
                      type="button"
                      variant="guiaaDiagnosis"
                      size="consultWide"
                      onClick={handleAIAnalysis}
                      disabled={loading}
                      className="group gap-2.5"
                    >
                      {loading ? t("consultation.processing") : t("consultation.generateCds")}
                    </Button>
                      {veterinarian?.membership_type?.toLowerCase() !== "premium" && 
                       (veterinarian?.consultations_remaining || 0) > 0 && (
                        <p className="consultation-trial-remaining">
                          {t("consultation.remainingConsultations", {
                            count: veterinarian.consultations_remaining,
                          })}
                        </p>
                      )}
                    </div>
                  ) : (
                    <div className="premium-required-message">
                      <div className="premium-required-icon" aria-hidden="true">⭐</div>
                      <h4>{t("consultation.l5PremiumTitle")}</h4>
                      <p>
                        {t("consultation.l5PremiumBody")}
                      </p>
                      <Button
                        type="button"
                        onClick={() => setView("membership")}
                        className="mt-2.5"
                      >
                        {t("consultation.viewPremiumPlans")}
                      </Button>
                    </div>
                  )}
                </div>
              ) : (
                <div className="analysis-result">
                  <h3>{t("consultation.specializedAnalysis")}</h3>
                  <div className="analysis-content">
                    <ClinicalAnalysisView text={aiAnalysis} />
                  </div>

                  <div className="consultation-rating">
                    <div className="consultation-rating-title">{t("consultation.rateTitle")}</div>
                    <div className="consultation-rating-paws">
                      <StarRating
                        value={rating || 0}
                        max={5}
                        size="lg"
                        color="#3d9b8f"
                        disabled={savingRating}
                        aria-label={t("consultation.rateAria")}
                        getStarAriaLabel={(value) => t("consultation.rateValueAria", { value })}
                        onChange={handleSetRating}
                      />
                      {ratingSaved && <span className="consultation-rating-saved">{t("consultation.ratingSaved")}</span>}
                    </div>
                  </div>

                  <div className="analysis-actions">
                    <Button
                      type="button"
                      onClick={() => setView("consultation-history")}
                    >
                      {t("consultation.viewInHistory")}
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => {
                        setStep(1);
                        setConsultationId(null);
                        setAiAnalysis(null);
                        setRating(null);
                        setRatingSaved(false);
                        setFormData({
                          fecha: new Date().toISOString().split("T")[0],
                          nombre_mascota: "",
                          nombre_dueño: "",
                          raza: "",
                          mix: "",
                          edad: "",
                          peso: "",
                          condicion_corporal: "3",
                          sexo: "",
                          estado_reproductivo: "",
                          vacunas_vigentes: "",
                          vacunas_cual: "",
                          desparasitacion_interna: "",
                          desparasitacion_interna_cual: "",
                          desparasitacion_externa: "",
                          desparasitacion_externa_producto: "",
                          desparasitacion_externa_fecha: "",
                          habitat: "",
                          zona_geografica: "",
                          alimentacion_seco: "",
                          alimentacion_humedo: "",
                          alimentacion_casero: "",
                          alimentacion_frecuencia: "",
                          paseos: "",
                          paseos_frecuencia: "",
                          baños_estetica: "",
                          baños_fecha: "",
                          cirugias_previas: "",
                          cirugias_cual: "",
                          aspecto_pelaje: "",
                          aspecto_piel: "",
                          aspecto_oidos: "",
                          aspecto_ojos: "",
                          aspecto_otros: "",
                          vomito: "NO",
                          vomito_color: "",
                          vomito_aspecto: "",
                          diarrea: "NO",
                          diarrea_color: "",
                          diarrea_aspecto: "",
                          orina: "NO",
                          orina_color: "",
                          orina_olor: "",
                          secrecion_nasal: "NO",
                          secrecion_nasal_color: "",
                          secrecion_nasal_aspecto: "",
                          secrecion_ocular: "NO",
                          secrecion_ocular_color: "",
                          dientes: "limpios",
                          dientes_otros: "",
                          piel_condicion: "normal",
                          ultima_comida: "",
                          ultima_comida_fecha: "",
                          liquidos: "",
                          liquidos_cantidad: "",
                          actividad_general: "ACTIVO",
                          medicamentos: "NO",
                          medicamentos_cual: "",
                          detalle_paciente: "",
                        });
                        setSelectedCategory("");
                      }}
                    >
                      Nueva Consulta
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }
};

export default App;
