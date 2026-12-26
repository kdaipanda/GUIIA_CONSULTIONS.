/**
 * fetch con timeout y reintento opcional en 502/503/504 (arranque en frío del backend).
 */
import i18n from "../i18n";

function tErr(key) {
  return i18n.t(`errors.${key}`, { ns: "common" });
}

function requestMethod(options = {}) {
  return String(options.method || "GET").toUpperCase();
}

function canSafelyRetry(options = {}, retryUnsafeMethods = false) {
  if (retryUnsafeMethods) return true;
  return ["GET", "HEAD", "OPTIONS"].includes(requestMethod(options));
}

export async function fetchWithTimeout(url, options = {}, config = {}) {
  const {
    timeoutMs = 30000,
    retries = 0,
    retryStatuses = [502, 503, 504],
    retryDelayMs = 1200,
    retryUnsafeMethods = false,
  } = config;

  let lastError = null;
  const effectiveRetries = canSafelyRetry(options, retryUnsafeMethods) ? retries : 0;

  for (let attempt = 0; attempt <= effectiveRetries; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);

    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal,
      });

      if (
        attempt < effectiveRetries &&
        retryStatuses.includes(response.status)
      ) {
        await new Promise((resolve) => setTimeout(resolve, retryDelayMs));
        continue;
      }

      return response;
    } catch (err) {
      lastError = err;
      const aborted = err?.name === "AbortError";
      if (aborted) {
        throw new Error(tErr("requestTimeout"));
      }
      if (attempt < effectiveRetries) {
        await new Promise((resolve) => setTimeout(resolve, retryDelayMs));
        continue;
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  throw lastError || new Error(tErr("requestIncomplete"));
}

/**
 * POST/GET JSON con reintentos si el cuerpo viene vacío o la API responde 502/503/504.
 */
export async function fetchJsonWithRetry(url, options = {}, config = {}) {
  const { formatApiErrorDetail, friendlyFetchError } = await import("./friendlyFetchError");
  const {
    timeoutMs = 45000,
    retries = 2,
    retryDelayMs = 1500,
    retryUnsafeMethods = false,
  } = config;

  let lastError = null;
  const effectiveRetries = canSafelyRetry(options, retryUnsafeMethods) ? retries : 0;

  for (let attempt = 0; attempt <= effectiveRetries; attempt += 1) {
    if (attempt > 0) {
      await new Promise((resolve) => setTimeout(resolve, retryDelayMs));
    }

    try {
      const response = await fetchWithTimeout(url, options, {
        timeoutMs,
        retries: effectiveRetries > 0 ? 2 : 0,
        retryDelayMs,
        retryUnsafeMethods,
      });
      const text = await response.text();

      if (!response.ok) {
        let detail = null;
        if (text.trim()) {
          try {
            detail = JSON.parse(text)?.detail;
          } catch {
            /* ignore */
          }
        }
        lastError = new Error(
          formatApiErrorDetail(detail, friendlyFetchError(response.status, url)) ||
            i18n.t("errors.serverStatus", { ns: "common", status: response.status }),
        );
        if (attempt < effectiveRetries && [502, 503, 504].includes(response.status)) {
          continue;
        }
        throw lastError;
      }

      if (!text.trim()) {
        lastError = new Error(tErr("emptyResponse"));
        if (attempt < effectiveRetries) continue;
        throw lastError;
      }

      try {
        return JSON.parse(text);
      } catch {
        lastError = new Error(tErr("invalidResponseRetry"));
        if (attempt < effectiveRetries) continue;
        throw lastError;
      }
    } catch (err) {
      lastError = err;
      if (attempt < effectiveRetries) continue;
      throw err;
    }
  }

  throw lastError || new Error(tErr("requestIncomplete"));
}
