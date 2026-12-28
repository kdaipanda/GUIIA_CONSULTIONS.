import { isPlatformAdminEmail } from "./platformAdmin";

/** Control de acceso por membresía — alineado con backend/membership_access.py */

export const MEMBERSHIP_FEATURES = {
  inventory: "inventory",
  billing: "billing",
  reports: "reports",
  multiespecies: "multiespecies",
  expertMode: "expert_mode",
  advancedAnalysis: "advanced_analysis",
  medicalImages: "medical_images",
};

const FEATURE_ACCESS = {
  inventory: new Set(["professional", "premium", "trial"]),
  billing: new Set(["professional", "premium", "trial"]),
  reports: new Set(["professional", "premium", "trial"]),
  multiespecies: new Set(["professional", "premium", "trial"]),
  expert_mode: new Set(["premium"]),
  advanced_analysis: new Set(["premium", "trial"]),
  medical_images: new Set(["premium"]),
};

export const FEATURE_UPGRADE_MESSAGES = {
  inventory: "El inventario requiere membresía Profesional o Premium.",
  billing: "Ventas y facturación requieren membresía Profesional o Premium.",
  reports: "Los reportes clínicos requieren membresía Profesional o Premium.",
  multiespecies: "Las consultas multiespecie requieren membresía Profesional o Premium.",
  expert_mode: "Manejo Experto está disponible solo con membresía Premium.",
  advanced_analysis: "La síntesis clínica CDS L5 requiere membresía Premium.",
  medical_images: "La interpretación de laboratorio (PDF y estudios) requiere membresía Premium.",
};

export const TRIAL_CONSULTATION_LIMIT = 3;

export const TRIAL_EXHAUSTED_MESSAGE =
  "Has agotado tus 3 consultas de prueba. Suscríbete a un plan de membresía para continuar usando GUIAA.";

function parseGrantUntil(value) {
  if (!value) return null;
  const dt = new Date(value);
  return Number.isNaN(dt.getTime()) ? null : dt;
}

/** Grant personal de features Premium; no aplica a miembros con overlay de org. */
export function hasActivePremiumFeaturesGrant(veterinarian) {
  if (!veterinarian) return false;
  if ((veterinarian.membership_source || "").toLowerCase() === "organization") return false;
  if (veterinarian.premium_features_active === true) return true;
  if (veterinarian.premium_features_active === false) return false;
  const until = parseGrantUntil(veterinarian.premium_features_until);
  if (!until) return false;
  return until.getTime() > Date.now();
}

/** Plan real de cupo/billing (ignora grant de features). */
export function getBillingPlan(veterinarian) {
  if (!veterinarian) return "basic";
  const membershipType = veterinarian.membership_type?.toLowerCase();
  const remaining = veterinarian.consultations_remaining ?? 0;
  if (membershipType) return membershipType;
  // Perfil incompleto/stub: la UI no debe bloquear el trial antes de hidratar
  // /api/auth/profile; el backend valida el cupo real en las rutas críticas.
  if (veterinarian.consultations_remaining == null) return "trial";
  if (remaining > 0) return "trial";
  return "basic";
}

/** Plan efectivo para FEATURES (puede elevarse con premium_features_until). */
export function getEffectivePlan(veterinarian, { platformAdmin = false } = {}) {
  if (platformAdmin) return "premium";
  if (!veterinarian) return "basic";
  if (hasActivePremiumFeaturesGrant(veterinarian)) return "premium";
  return getBillingPlan(veterinarian);
}

export function canAccessFeature(veterinarian, feature, options = {}) {
  const allowedPlans = FEATURE_ACCESS[feature];
  if (!allowedPlans) return false;
  const plan = getEffectivePlan(veterinarian, options);
  return allowedPlans.has(plan);
}

/** Interpretación de laboratorio (PDF / estudios) — solo Premium. */
export function canUseMedicalImages(veterinarian, options = {}) {
  return canAccessFeature(veterinarian, MEMBERSHIP_FEATURES.medicalImages, options);
}

export function getFeatureUpgradeMessage(feature) {
  return FEATURE_UPGRADE_MESSAGES[feature] || "Tu plan no incluye esta función.";
}

export function getTrialExhaustedMessage() {
  return TRIAL_EXHAUSTED_MESSAGE;
}

/**
 * ¿Puede iniciar una nueva consulta CDS?
 * Usa membership_type + cupo reales (NO el grant de features).
 */
export function canCreateConsultation(veterinarian, options = {}) {
  if (options.platformAdmin) return true;
  if (options.orgRole === "receptionist") return false;
  if (!veterinarian) return false;

  // Perfil incompleto/stub: no bloquear en UI; el API valida el cupo real.
  if (veterinarian.consultations_remaining == null) return true;

  const membershipType = veterinarian.membership_type?.toLowerCase() || null;
  const remaining = Number(veterinarian.consultations_remaining ?? 0);

  // Cupo real: incluso Premium comercial descuenta; no tratar grant como ilimitado.
  if (membershipType && remaining > 0) return true;
  if (!membershipType && remaining > 0) return true;
  return false;
}

/**
 * Prueba sin estrenar: aún conserva las 3 consultas. El cupo se descuenta al
 * completar el análisis, así que sigue en 3 hasta ver el primer resultado.
 */
export function isAwaitingFirstTrialConsultation(veterinarian, options = {}) {
  if (options.platformAdmin) return false;
  if (!veterinarian) return false;
  if (veterinarian.membership_type) return false;
  if ((veterinarian.membership_source || "").toLowerCase() === "organization") return false;
  return (veterinarian.consultations_remaining ?? 0) >= TRIAL_CONSULTATION_LIMIT;
}

export function isTrialExhausted(veterinarian, options = {}) {
  if (options.platformAdmin) return false;
  if (!veterinarian) return false;
  if (veterinarian.membership_source === "organization") return false;
  if (veterinarian.membership_type) return false;
  // Sin cupo hidratado todavía: no marcar agotado (evita falsos positivos del stub).
  if (veterinarian.consultations_remaining == null) return false;
  return Number(veterinarian.consultations_remaining) <= 0;
}

/**
 * Membresía de pago con fecha de vencimiento ya pasada (p. ej. Premium sin renovar).
 * No aplica a trial sin membership_type ni a la cuenta master de plataforma.
 */
export function isMembershipExpired(veterinarian, options = {}) {
  if (options.platformAdmin) return false;
  if (!veterinarian?.membership_type) return false;
  if (isPlatformAdminEmail(veterinarian.email) || veterinarian.platform_admin === true) {
    return false;
  }
  if ((veterinarian.membership_source || "").toLowerCase() === "organization") {
    return false;
  }
  const raw = veterinarian.membership_expires;
  if (!raw) return false;
  const expiry = new Date(raw);
  if (Number.isNaN(expiry.getTime())) return false;
  return expiry.getTime() < Date.now();
}

export function requiresProfessionalPlan(veterinarian, options = {}) {
  return (
    canAccessFeature(veterinarian, MEMBERSHIP_FEATURES.inventory, options) &&
    canAccessFeature(veterinarian, MEMBERSHIP_FEATURES.billing, options) &&
    canAccessFeature(veterinarian, MEMBERSHIP_FEATURES.reports, options)
  );
}
