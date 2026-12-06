import asyncio
import base64
import os
import re
import secrets
import string
import sys
import io
import socket
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

# Configurar UTF-8 para Windows al inicio del módulo
if sys.platform == "win32":
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
    except (AttributeError, OSError):
        # Si stdout/stderr no tienen buffer (ej. en algunos entornos), ignorar
        pass

import certifi
import httpx
try:
    from anthropic import Anthropic  # type: ignore
    from anthropic._exceptions import APIStatusError  # type: ignore
except Exception:  # noqa: BLE001
    # En modo local "simple" Anthropic es opcional.
    Anthropic = None  # type: ignore[assignment]
    APIStatusError = Exception  # type: ignore[assignment]
from dotenv import load_dotenv
from starlette.requests import Request
from starlette.responses import JSONResponse

import auth_security
import cedula_verification
import email_notifications
import meta_capi
import password_auth
import rate_limit
import trial_survey
from membership_catalog import (
    CONSULTATION_CREDIT_PACKAGES,
    FEATURED_PLAN_KEY,
    MEMBERSHIP_INFO_ITEMS,
    MEMBERSHIP_PACKAGES,
    get_membership_consultations,
)
from stripe_checkout_config import (
    build_stripe_checkout_session_kwargs,
    create_stripe_checkout_session,
    inspect_premium_promotion_status,
    is_async_payment_pending,
    is_auto_apply_premium_promo_enabled,
    is_membership_promotion_codes_enabled,
    is_oxxo_enabled,
    membership_promotion_checkout_kwargs,
    premium_promotion_code_label,
    resolve_premium_promotion_discount,
    session_has_discount,
    stripe_payment_method_types,
)
from membership_access import (
    filter_categories_for_plan,
    has_unlimited_consultations,
    require_feature_for_profile,
    validate_consultation_category,
)
from payment_fulfillment import fulfill_paid_transaction, sync_transaction_status
from lab_pdf_converter import convert_pdf_bytes_to_markdown
from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from starlette.requests import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from starlette.responses import Response
from pydantic import BaseModel, Field
from supabase_client import (
    SupabaseConfigError,
    claim_consultation_for_analysis,
    count_consultations_by_user,
    debit_consultation_credit,
    get_consultation_by_id,
    get_payment_transaction_by_session_id,
    get_profile,
    get_profile_by_email,
    get_profile_by_cedula,
    get_profile_by_credentials,
    normalize_professional_id,
    professional_id_key,
    insert_consultation,
    insert_medical_image,
    insert_payment_transaction,
    list_consultations,
    list_medical_images,
    list_medical_images_for_consultation,
    list_profiles,
    restore_consultation_credit,
    update_consultation,
    update_payment_transaction,
    update_profile,
    upload_bytes_to_storage,
    upsert_profile,
)

# Stripe SDK (opcional)
try:
    import stripe
except ImportError:
    stripe = None
    print("[WARNING] Stripe SDK no disponible. Los pagos funcionarán en modo simulado.")

# Load environment variables
# En producción (Railway, Render, etc.), las variables se cargan desde el sistema
# En desarrollo local, se cargan desde el archivo .env
# IMPORTANTE: En producción, las variables del sistema tienen prioridad sobre .env
env_file_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(env_file_path):
    # override=False: variables del sistema tienen prioridad.
    # latin-1: tolera .env locales con bytes no UTF-8 (p. ej. Windows-1252).
    load_dotenv(dotenv_path=env_file_path, override=False, encoding="latin-1")
else:
    # Si no existe .env, intentar cargar desde el directorio actual
    load_dotenv(override=False)

# Log para debugging (solo en desarrollo)
if os.getenv("RAILWAY_ENVIRONMENT") is None and os.getenv("RENDER") is None:
    print(f"[DEBUG] Variables cargadas desde: {env_file_path if os.path.exists(env_file_path) else 'sistema'}")

app = FastAPI(title="Savant Vet API - Local Version")

# CORS middleware
CORS_ALLOW_ORIGINS = os.getenv("CORS_ALLOW_ORIGINS", "").strip()
if CORS_ALLOW_ORIGINS:
    cors_allow_origins = [
        origin.strip() for origin in CORS_ALLOW_ORIGINS.split(",") if origin.strip()
    ]
else:
    cors_allow_origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://guiaa.vet",
        "https://www.guiaa.vet",
    ]

# En desarrollo local: permitir frontend en IP de red (ej. 192.168.x.x:3000)
if CORS_ALLOW_ORIGINS:
    _cors_origin_regex = r"https?://.*\.(trycloudflare\.com|vercel\.app)"
else:
    _cors_origin_regex = (
        r"https?://(?:"
        r"(?:localhost|127\.0\.0\.1|"
        r"192\.168\.\d{1,3}\.\d{1,3}|"
        r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
        r"172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}|"
        r"guiaa\.vet|www\.guiaa\.vet)"
        r"(?::\d+)?"
        r"|.*\.(?:trycloudflare\.com|vercel\.app|guiaa\.vet)"
        r")"
    )

# CORS se registra después del middleware de seguridad (más abajo) para que
# las respuestas 401/403 también incluyan cabeceras CORS en el navegador.


async def _send_meta_purchase_if_needed(transaction: Dict[str, Any], session_id: str) -> None:
    """Envía Purchase a Meta CAPI una sola vez por sesión de checkout."""
    if not meta_capi.is_meta_capi_enabled() or transaction.get("meta_capi_purchase_sent"):
        return

    veterinarian_id = (transaction.get("veterinarian_id") or "").strip()
    veterinarian = None
    if veterinarian_id:
        veterinarian, _ = get_profile(veterinarian_id)

    package_id = transaction.get("package") or transaction.get("package_id")
    sent = await meta_capi.track_purchase_capi(
        session_id=session_id,
        purchase_type=transaction.get("type"),
        package_id=package_id,
        value=transaction.get("amount"),
        currency=(transaction.get("currency") or "mxn"),
        veterinarian_id=veterinarian_id or None,
        email=veterinarian.get("email") if veterinarian else None,
        phone=veterinarian.get("telefono") if veterinarian else None,
    )
    if not sent:
        return

    err = update_payment_transaction(
        session_id,
        {
            "meta_capi_purchase_sent": True,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    if err:
        print(f"[WARN] Meta CAPI flag no guardado para {session_id}: {err}")


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)

    path = request.url.path
    if auth_security.is_blocked_debug_route(path):
        return JSONResponse(
            status_code=403,
            content={"detail": "Ruta no disponible"},
        )

    vet_id = None
    if path.startswith("/api/") and not auth_security.is_public_api_route(
        request.method, path
    ):
        auth_error = None
        try:
            vet_id = auth_security.authenticate_http_request(request)
        except HTTPException as exc:
            # En /api/cedula/* un Bearer viejo/inválido no debe impedir el nonce de flujo.
            auth_error = exc
            vet_id = None

        if not vet_id and not auth_security.allow_insecure_vet_header():
            flow_vet_id = auth_security.try_authenticate_cedula_flow_request(request)
            if flow_vet_id:
                vet_id = flow_vet_id
            elif auth_error is not None:
                return JSONResponse(
                    status_code=auth_error.status_code,
                    content={"detail": auth_error.detail},
                )
            else:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Sesión requerida. Inicia sesión de nuevo."},
                )

    auth_security.set_request_vet_id(vet_id)
    try:
        response = await call_next(request)
    finally:
        auth_security.set_request_vet_id(None)

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"

    env = os.getenv("ENVIRONMENT", os.getenv("NODE_ENV", "development")).lower()
    if env in ("production", "prod") or request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains; preload"
        )

    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allow_origins,
    allow_origin_regex=_cors_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
    expose_headers=["*"],
)


from clinic_routes import clinic_router
from owner_routes import owner_router
from voice_guide import voice_guide_router

app.include_router(clinic_router)
app.include_router(owner_router)
app.include_router(voice_guide_router)

# Database setup - usando Supabase
STRIPE_API_KEY = os.getenv("STRIPE_API_KEY", "").strip()
STRIPE_PUBLISHABLE_KEY = os.getenv("STRIPE_PUBLISHABLE_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL_DEFAULT = "claude-sonnet-5-5"
# Modelos retirados / previos; se remapean al default actual.
DEPRECATED_ANTHROPIC_MODELS = {
    "claude-sonnet-4-6": ANTHROPIC_MODEL_DEFAULT,
    "claude-sonnet-4-5": ANTHROPIC_MODEL_DEFAULT,
    "claude-sonnet-4-5-20250929": ANTHROPIC_MODEL_DEFAULT,
    "claude-sonnet-4-20250514": ANTHROPIC_MODEL_DEFAULT,
    "claude-3-5-sonnet-20241022": ANTHROPIC_MODEL_DEFAULT,
    "claude-3-5-sonnet-latest": ANTHROPIC_MODEL_DEFAULT,
}


def _resolve_anthropic_model(raw: Optional[str]) -> str:
    model = (raw or "").strip() or ANTHROPIC_MODEL_DEFAULT
    mapped = DEPRECATED_ANTHROPIC_MODELS.get(model)
    if mapped:
        print(f"[WARN] ANTHROPIC_MODEL '{model}' está obsoleto; usando '{mapped}'.")
        return mapped
    return model


ANTHROPIC_MODEL = _resolve_anthropic_model(os.getenv("ANTHROPIC_MODEL"))
def _get_int_env(key: str, default: int) -> int:
    raw = os.getenv(key, "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return default


def _get_float_env(key: str, default: float) -> float:
    raw = os.getenv(key, "").strip()
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return default


# Claude Sonnet 4 soporta hasta 200,000 tokens de salida
ANTHROPIC_MAX_TOKENS = _get_int_env("ANTHROPIC_MAX_TOKENS", 16000)
ANTHROPIC_TEMPERATURE = _get_float_env("ANTHROPIC_TEMPERATURE", 0.01)
ANTHROPIC_TOP_P = _get_float_env("ANTHROPIC_TOP_P", 0.9)
ANTHROPIC_TOP_K = _get_int_env("ANTHROPIC_TOP_K", 50)
ANTHROPIC_METADATA_SOURCE = os.getenv("ANTHROPIC_SOURCE", "savant-vet-local").strip() or "savant-vet-local"
ANTHROPIC_INSTRUCTIONS_FILE = os.getenv(
    "ANTHROPIC_INSTRUCTIONS_FILE",
    os.path.join(os.path.dirname(__file__), "instrucciones_veterinarias.txt"),
).strip()


def _anthropic_use_top_p() -> bool:
    return os.getenv("ANTHROPIC_USE_TOP_P", "").strip().lower() in ("1", "true", "yes")


def _anthropic_disable_sampling() -> bool:
    """Algunos modelos nuevos rechazan temperature/top_p/top_k con HTTP 400."""
    raw = os.getenv("ANTHROPIC_DISABLE_SAMPLING", "").strip().lower()
    if raw in ("0", "false", "no"):
        return False
    if raw in ("1", "true", "yes"):
        return True
    return _model_rejects_sampling(ANTHROPIC_MODEL)


def _model_rejects_sampling(model: str) -> bool:
    """Claude 4.5+ / 5.x no aceptan temperature ni top_p (invalid_request_error)."""
    m = (model or "").lower()
    markers = (
        "sonnet-4-5",
        "sonnet-4.5",
        "sonnet-4-6",
        "sonnet-4.6",
        "sonnet-5",
        "opus-4-5",
        "opus-4.5",
        "opus-4-6",
        "opus-4.6",
        "opus-5",
        "haiku-4-5",
        "haiku-4.5",
        "haiku-4-6",
        "haiku-4.6",
        "haiku-5",
    )
    return any(marker in m for marker in markers)


def _anthropic_output_config() -> Dict[str, Any]:
    """effort para Claude 5.x (output_config). Vacío = no enviar."""
    effort = (os.getenv("ANTHROPIC_EFFORT") or "").strip().lower()
    if not effort:
        # medium: buen equilibrio calidad/latencia (high a veces >60s y el proxy corta).
        if "sonnet-5" in (ANTHROPIC_MODEL or "").lower() or "opus-5" in (
            ANTHROPIC_MODEL or ""
        ).lower():
            effort = "medium"
        else:
            return {}
    if effort not in ("low", "medium", "high", "max"):
        return {}
    return {"output_config": {"effort": effort}}


_SAMPLING_PARAM_KEYS = ("temperature", "top_p", "top_k", "extra_body", "output_config")


def _anthropic_create_accepts_temperature() -> bool:
    """SDK anthropic>=1.0 quitó temperature/top_p/top_k de messages.create()."""
    if Anthropic is None:
        return True
    try:
        import inspect

        from anthropic.resources.messages.messages import Messages  # type: ignore

        return "temperature" in inspect.signature(Messages.create).parameters
    except Exception:
        return False


def _anthropic_sampling_params(*, temperature: Optional[float] = None) -> Dict[str, Any]:
    """
    Compatibilidad SDK 0.x / 1.x:
    - SDK 1.0+ ya no acepta temperature/top_p/top_k como kwargs → van en extra_body.
    - Modelos recientes no aceptan temperature y top_p a la vez.
    - ANTHROPIC_DISABLE_SAMPLING=1 omite sampling por completo.
    """
    if _anthropic_disable_sampling() or _model_rejects_sampling(ANTHROPIC_MODEL):
        return {}

    sampling: Dict[str, Any] = {}
    if _anthropic_use_top_p():
        sampling["top_p"] = ANTHROPIC_TOP_P
    else:
        sampling["temperature"] = (
            ANTHROPIC_TEMPERATURE if temperature is None else temperature
        )
    if ANTHROPIC_TOP_K:
        sampling["top_k"] = ANTHROPIC_TOP_K
    if not sampling:
        return {}

    if not _anthropic_create_accepts_temperature():
        return {"extra_body": sampling}
    return sampling


def _sampling_rejected(exc: BaseException) -> bool:
    err = str(exc).lower()
    return any(key in err for key in ("temperature", "top_p", "top_k", "extra inputs"))


def _create_with_sampling_fallback(create_fn, create_kwargs: Dict[str, Any]):
    """Crea el mensaje y, si Anthropic rechaza sampling, reintenta sin esos params."""
    try:
        return create_fn(**create_kwargs)
    except TypeError as exc:
        if not _sampling_rejected(exc):
            raise
        for key in _SAMPLING_PARAM_KEYS:
            create_kwargs.pop(key, None)
        print(f"[WARN] Anthropic create sin sampling ({exc})")
        return create_fn(**create_kwargs)
    except APIStatusError as exc:
        if exc.status_code != 400 or not _sampling_rejected(exc):
            raise
        for key in _SAMPLING_PARAM_KEYS:
            create_kwargs.pop(key, None)
        print(f"[WARN] Anthropic 400 por sampling; reintento sin temperature ({exc})")
        return create_fn(**create_kwargs)


anthropic_client: Optional[Anthropic] = (
    Anthropic(api_key=ANTHROPIC_API_KEY) if (Anthropic and ANTHROPIC_API_KEY) else None
)
SYSTEM_INSTRUCTIONS_CACHE: Optional[str] = None
SYSTEM_INSTRUCTIONS_MTIME: Optional[float] = None


def _load_system_instructions() -> Optional[str]:
    """
    Carga el prompt base desde instrucciones_veterinarias.txt.
    - Se cachea, pero se recarga automáticamente si el archivo cambió (mtime).
    """
    global SYSTEM_INSTRUCTIONS_CACHE, SYSTEM_INSTRUCTIONS_MTIME

    if ANTHROPIC_INSTRUCTIONS_FILE and os.path.exists(ANTHROPIC_INSTRUCTIONS_FILE):
        try:
            mtime = os.path.getmtime(ANTHROPIC_INSTRUCTIONS_FILE)
        except OSError:
            mtime = None

        # Cache hit si no ha cambiado
        if (
            SYSTEM_INSTRUCTIONS_CACHE is not None
            and SYSTEM_INSTRUCTIONS_MTIME is not None
            and mtime is not None
            and mtime == SYSTEM_INSTRUCTIONS_MTIME
        ):
            return SYSTEM_INSTRUCTIONS_CACHE

        try:
            with open(ANTHROPIC_INSTRUCTIONS_FILE, "r", encoding="utf-8") as file:
                SYSTEM_INSTRUCTIONS_CACHE = file.read().strip()
                SYSTEM_INSTRUCTIONS_MTIME = mtime
        except OSError as exc:
            print(f"[WARN] No se pudo leer {ANTHROPIC_INSTRUCTIONS_FILE}: {exc}")
            SYSTEM_INSTRUCTIONS_CACHE = None
            SYSTEM_INSTRUCTIONS_MTIME = None
    else:
        SYSTEM_INSTRUCTIONS_CACHE = None
        SYSTEM_INSTRUCTIONS_MTIME = None
    return SYSTEM_INSTRUCTIONS_CACHE


@app.get("/api/debug/instructions")
async def debug_instructions():
    """
    Debug: confirma si el backend está leyendo instrucciones_veterinarias.txt.
    No expone el contenido por seguridad; solo metadatos.
    """
    path = ANTHROPIC_INSTRUCTIONS_FILE
    exists = bool(path and os.path.exists(path))
    mtime = None
    if exists and path:
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = None
    txt = _load_system_instructions()
    return {
        "instructions_file": path,
        "exists": exists,
        "loaded": bool(txt),
        "length": len(txt or ""),
        "mtime": mtime,
        # En este proyecto usamos SOLO instrucciones_veterinarias.txt como system prompt.
        "anthropic_instructions_only": True,
    }


async def send_llm_message(
    content: List[Dict[str, Any]],
    *,
    compress_user: bool = True,
) -> str:
    """
    Helper para enviar mensajes al API de Anthropic.
    SOLO usa el system prompt desde instrucciones_veterinarias.txt (sin otros prompts).
    Con Headroom habilitado: cache del system prompt + compresión conservadora del usuario
    (desactivable con compress_user=False, p. ej. interpretación de laboratorio).
    """
    from headroom_llm import (
        build_system_with_cache,
        get_headroom_mode,
        get_llm_client,
        is_headroom_client_enabled,
        is_headroom_enabled,
        is_sqlite_headroom_error,
        optimize_consultation_messages,
    )
    if not ANTHROPIC_API_KEY:
        # Verificar si está en el sistema pero no se cargó
        system_key = os.getenv("ANTHROPIC_API_KEY", "")
        is_production = os.getenv("RAILWAY_ENVIRONMENT") is not None or os.getenv("RENDER") is not None
        
        if system_key and not ANTHROPIC_API_KEY:
            # La variable está en el sistema pero no se cargó correctamente
            raise ValueError(
                "ANTHROPIC_API_KEY está en el sistema pero no se cargó. "
                "Reinicia el servicio en Railway/Render."
            )
        elif is_production:
            raise ValueError(
                "ANTHROPIC_API_KEY no está configurada en Railway/Render. "
                "Ve a Variables en tu servicio y agrega: ANTHROPIC_API_KEY=sk-ant-api-..."
            )
        else:
            raise ValueError(
                "ANTHROPIC_API_KEY no está configurada. "
                "En desarrollo: añádela en backend/.env. "
                "En producción: configúrala como variable de entorno en Railway/Render."
            )

    # Si la librería no está instalada, evita el crash "'NoneType' object is not callable"
    if Anthropic is None:
        raise ValueError(
            "El paquete 'anthropic' no está instalado en el backend. "
            "Instálalo con: pip install anthropic (o instala requirements_simple.txt)."
        )

    global anthropic_client
    if anthropic_client is None:
        anthropic_client = Anthropic(api_key=ANTHROPIC_API_KEY)

    # SOLO usar el prompt desde instrucciones_veterinarias.txt como system prompt.
    # Si el archivo no existe o está vacío, lanzar error.
    file_instructions = _load_system_instructions()
    if not file_instructions:
        raise ValueError(
            f"El archivo de instrucciones '{ANTHROPIC_INSTRUCTIONS_FILE}' no existe o está vacío. "
            "Este archivo es obligatorio para generar análisis con Claude."
        )
    system_prompt = file_instructions
    system_param = build_system_with_cache(system_prompt)
    messages_payload = [{"role": "user", "content": content}]
    if compress_user and is_headroom_enabled():
        messages_payload, _hr_stats = optimize_consultation_messages(
            messages_payload,
            ANTHROPIC_MODEL,
        )
        if _hr_stats.get("tokens_saved"):
            print(
                f"[Headroom] consulta: {_hr_stats['tokens_before']} -> "
                f"{_hr_stats['tokens_after']} tokens "
                f"(ahorro {_hr_stats['tokens_saved']})"
            )
    elif not compress_user:
        print("[Headroom] compresión de usuario omitida (interpretación de laboratorio)")

    llm_client = get_llm_client(anthropic_client)

    def _call_claude() -> str:
        create_kwargs: Dict[str, Any] = {
            "model": ANTHROPIC_MODEL,
            "max_tokens": ANTHROPIC_MAX_TOKENS,
            **_anthropic_sampling_params(),
            **_anthropic_output_config(),
            "system": system_param,
            "messages": messages_payload,
        }

        def _do_create(client: Any, *, with_headroom_mode: bool, **kwargs: Any):
            if with_headroom_mode and is_headroom_client_enabled() and hasattr(client, "messages"):
                return client.messages.create(
                    **kwargs,
                    headroom_mode=get_headroom_mode(),
                )
            return client.messages.create(**kwargs)

        try:
            response = _create_with_sampling_fallback(
                lambda **kw: _do_create(
                    llm_client,
                    with_headroom_mode=True,
                    **kw,
                ),
                create_kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            # Headroom/SQLite no debe tumbar el análisis clínico.
            if anthropic_client is None or not is_sqlite_headroom_error(exc):
                raise
            print(f"[WARN] Headroom/SQLite falló; reintento Claude directo: {exc}")
            response = _create_with_sampling_fallback(
                lambda **kw: _do_create(
                    anthropic_client,
                    with_headroom_mode=False,
                    **kw,
                ),
                dict(create_kwargs),
            )

        text_blocks = [
            block.text
            for block in response.content
            if getattr(block, "type", "") == "text"
        ]
        return "".join(text_blocks).strip() or "No se obtuvo respuesta del modelo."

    try:
        return await asyncio.to_thread(_call_claude)
    except APIStatusError as exc:
        error_message = exc.message or getattr(exc, "body", {}).get("error", {}).get(
            "message", "Error desconocido"
        )
        raise RuntimeError(f"Error Anthropic {exc.status_code}: {error_message}") from exc
    except Exception as exc:
        raise RuntimeError(f"Error al llamar a Anthropic: {exc}") from exc


# Base de datos: Supabase (ver supabase_client.py)
print("Usando Supabase como base de datos")

# Almacenamiento en memoria para datos temporales (2FA codes, etc.)
MEMORY_DB = {
    "temp_2fa_codes": {},
}

# ============================================
# CÉDULA PROFESIONAL (UPLOAD + VERIFICACIÓN)
# ============================================

CEDULA_STATUS_UNSUBMITTED = "unsubmitted"
CEDULA_STATUS_PENDING = "pending"
CEDULA_STATUS_VERIFIED = "verified"
CEDULA_STATUS_REJECTED = "rejected"

DEFAULT_CEDULA_MAX_BYTES = 10 * 1024 * 1024  # 10MB
ALLOWED_CEDULA_CONTENT_TYPES = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
}


def _resolve_cedula_upload_media_type(file: UploadFile, data: bytes) -> str:
    """Normaliza MIME del documento; algunos navegadores envían vacío u octet-stream."""
    media_type = (file.content_type or "").strip().lower()
    if media_type in ALLOWED_CEDULA_CONTENT_TYPES:
        return media_type

    filename = (file.filename or "").strip().lower()
    if filename.endswith(".pdf"):
        return "application/pdf"
    if filename.endswith(".png"):
        return "image/png"
    if filename.endswith(".jpg") or filename.endswith(".jpeg"):
        return "image/jpeg"

    # Magic bytes
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    return media_type


# Profesiones aceptadas para veterinarios (normalizadas / tolerantes)
ALLOWED_VET_PROFESSIONS = {
    "MEDICO VETERINARIO ZOOTECNISTA",
    "MÉDICO VETERINARIO ZOOTECNISTA",
    "MEDICO VETERINARIO",
    "MÉDICO VETERINARIO",
    "VETERINARIA",
    "VETERINARIO",
}


def _norm_text(s: str) -> str:
    s = (s or "").strip()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.upper()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _profession_is_vet(prof: str) -> bool:
    p = _norm_text(prof)
    if not p:
        return False
    allowed = {_norm_text(x) for x in ALLOWED_VET_PROFESSIONS}
    if p in allowed:
        return True
    return ("VETERINAR" in p) or ("ZOOTECN" in p and "VETERIN" in p)


class CedulaUploadResponse(BaseModel):
    status: str
    cedula_document_url: Optional[str] = None
    message: Optional[str] = None


class CedulaVerifyRequest(BaseModel):
    veterinarian_id: Optional[str] = None
    cedula_profesional: str
    expected_nombre: Optional[str] = None


class CedulaVerifyResponse(BaseModel):
    status: str
    verification_status: str
    sep_nombre: Optional[str] = None
    sep_profesion: Optional[str] = None
    message: Optional[str] = None
    access_token: Optional[str] = None
    token_type: Optional[str] = None
    expires_in: Optional[int] = None
    id: Optional[str] = None
    email: Optional[str] = None
    nombre: Optional[str] = None
    veterinarian_id: Optional[str] = None


async def _sep_dgp_lookup(cedula: str) -> Dict[str, Optional[str]]:
    """
    Lookup best-effort de cédula en el portal público SEP/DGP.

    El portal puede cambiar; por eso intentamos varios endpoints y parsers.
    Retorna dict con keys: nombre, profesion (si se puede extraer).
    """
    cedula = (cedula or "").strip()
    if not cedula or not cedula.isdigit():
        raise ValueError("Cédula inválida (debe ser numérica)")

    base = os.getenv("SEP_DGP_BASE_URL", "").strip() or "https://cedulaprofesional.sep.gob.mx"
    candidates = [
        f"{base}/cedula/buscaCedula?cedula={cedula}",
        f"{base}/cedula/buscaCedulaJson?cedula={cedula}",
        f"{base}/cedula/buscaCedula?cedula={cedula}&format=json",
        f"{base}/cedula/buscaCedulaProfesional?cedula={cedula}",
    ]

    timeout = httpx.Timeout(15.0, connect=10.0)
    headers = {
        "User-Agent": "GUIAA/1.0 (cedula-verifier)",
        "Accept": "text/html,application/json",
    }

    async with httpx.AsyncClient(
        timeout=timeout,
        verify=certifi.where(),
        follow_redirects=True,
    ) as client:
        last_exc: Optional[Exception] = None
        for url in candidates:
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code >= 400:
                    continue

                # Intentar JSON primero
                try:
                    data = resp.json()
                    if isinstance(data, list) and data:
                        item = data[0] if isinstance(data[0], dict) else {}
                    elif isinstance(data, dict):
                        item = data
                    else:
                        item = {}

                    nombre = (
                        item.get("nombre")
                        or item.get("NOMBRE")
                        or item.get("nombreCompleto")
                        or item.get("nombre_completo")
                    )
                    profesion = (
                        item.get("profesion")
                        or item.get("PROFESION")
                        or item.get("carrera")
                        or item.get("CARRERA")
                    )
                    if nombre or profesion:
                        return {"nombre": nombre, "profesion": profesion}
                except Exception:
                    pass

                # Fallback HTML: extraer campos comunes
                html = resp.text or ""
                nombre = None
                profesion = None

                m_nombre = re.search(
                    r"(?:Nombre(?:\(\s*s\s*\))?|Nombre\s+Completo)\s*:?\s*</[^>]+>\s*<[^>]+>\s*([^<]+)\s*<",
                    html,
                    re.IGNORECASE,
                )
                if m_nombre:
                    nombre = m_nombre.group(1).strip()

                m_prof = re.search(
                    r"(?:Profesi\w+|Carrera)\s*:?\s*</[^>]+>\s*<[^>]+>\s*([^<]+)\s*<",
                    html,
                    re.IGNORECASE,
                )
                if m_prof:
                    profesion = m_prof.group(1).strip()

                if not (nombre or profesion):
                    m_json = re.search(
                        r"\"nombre\"\s*:\s*\"([^\"]+)\"[\s\S]{0,600}?\"profesion\"\s*:\s*\"([^\"]+)\"",
                        html,
                        re.IGNORECASE,
                    )
                    if m_json:
                        nombre = m_json.group(1)
                        profesion = m_json.group(2)

                if nombre or profesion:
                    return {"nombre": nombre, "profesion": profesion}
            except Exception as exc:
                last_exc = exc
                continue

        if last_exc:
            raise RuntimeError(f"No se pudo consultar SEP/DGP: {last_exc}") from last_exc
        return {"nombre": None, "profesion": None}


async def _sep_dgp_lookup_with_retries(cedula: str, attempts: int = 3) -> Dict[str, Optional[str]]:
    last_exc: Optional[Exception] = None
    for i in range(max(1, attempts)):
        try:
            return await _sep_dgp_lookup(cedula)
        except Exception as exc:
            last_exc = exc
            await asyncio.sleep(0.7 * (2**i))
    raise RuntimeError(str(last_exc or "Error desconocido consultando SEP/DGP"))


# Animal categories
ANIMAL_CATEGORIES = {
    "perros": {
        "name": "Perros",
        "icon": "🐕",
    },
    "gatos": {
        "name": "Gatos",
        "icon": "🐈",
    },
    "tortugas": {
        "name": "Tortugas",
        "icon": "🐢",
    },
    "erizos": {
        "name": "Erizos",
        "icon": "🦔",
    },
    "hurones": {
        "name": "Hurones",
        "icon": "🦦",
    },
    "iguanas": {
        "name": "Iguanas",
        "icon": "🦎",
    },
    "hamsters": {
        "name": "Hámsters",
        "icon": "🐹",
    },
    "patos_pollos": {
        "name": "Patos/Pollos",
        "icon": "🦆",
    },
    "aves": {
        "name": "Aves",
        "icon": "🦜",
    },
    "conejos": {
        "name": "Conejos",
        "icon": "🐰",
    },
    "cuyos": {
        "name": "Cuyos",
        "icon": "🐹",
    },
}

# ============================================
# PYDANTIC MODELS
# ============================================


class VeterinarianRegister(BaseModel):
    nombre: str
    email: str
    telefono: str = Field(..., min_length=8)
    cedula_profesional: str
    profesional_pais: str = "MX"
    especialidad: str
    años_experiencia: int
    institucion: str
    password: str = Field(..., min_length=6)


class InviteRegister(BaseModel):
    token: str
    nombre: str
    telefono: str = Field(..., min_length=8)
    password: str = Field(..., min_length=6)
    # Solo veterinario (invite role=veterinarian)
    cedula_profesional: Optional[str] = None
    profesional_pais: str = "MX"
    especialidad: Optional[str] = None
    años_experiencia: Optional[int] = None
    institucion: Optional[str] = None


class InviteRegisterVerify(BaseModel):
    nonce: str
    code: str = Field(..., min_length=4, max_length=12)


class InviteRegisterResend(BaseModel):
    nonce: str


class VeterinarianLogin(BaseModel):
    email: str
    password: Optional[str] = None
    cedula_profesional: Optional[str] = None


class SetPasswordRequest(BaseModel):
    password: str = Field(..., min_length=6)
    current_password: Optional[str] = None


class TwoFactorVerify(BaseModel):
    nonce: str
    code: str


class SupportChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: List[Dict[str, str]] = Field(default_factory=list)
    context_view: Optional[str] = None


class SupportChatResponse(BaseModel):
    answer: str


class ConsultationCreate(BaseModel):
    animal_id: str
    category: str
    symptoms: str
    duration: str
    severity: str
    additional_info: Optional[str] = ""
    form_data: Dict[str, Any]


class PaymentRequest(BaseModel):
    package: Optional[str] = None
    package_id: Optional[str] = None
    billing_cycle: str
    origin_url: str
    veterinarian_id: Optional[str] = None


class ConsultationCreditsPurchaseRequest(BaseModel):
    veterinarian_id: str
    package_id: str
    origin_url: str
    quantity: int = 1

class ConsultationStageOne(BaseModel):
    veterinarian_id: str
    category: str
    consultation_data: Dict[str, Any]
    organization_id: Optional[str] = None
    client_id: Optional[str] = None
    patient_id: Optional[str] = None
    appointment_id: Optional[str] = None


class ConsultationPayloadUpdate(BaseModel):
    category: Optional[str] = None
    form_data: Optional[Dict[str, Any]] = None
    detalle_paciente: Optional[str] = None
    status: Optional[str] = None
    parametros_vitales: Optional[str] = None
    imagenes_videos: Optional[List[str]] = None
    laboratorio_estudios: Optional[str] = None
    ambiente_manejo: Optional[str] = None
    notas_adicionales: Optional[str] = None

class ObservationUpdate(BaseModel):
    detalle_paciente: str


class ConsultationRatingUpdate(BaseModel):
    rating: int = Field(..., ge=1, le=5)


class TrialSurveySubmit(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(..., min_length=5, max_length=2000)


# ============================================
# HELPER FUNCTIONS
# ============================================

# Usuarios de desarrollo que pasan verificación automáticamente
# Usuarios de desarrollo (pasan verificación de cédula automáticamente)
DEV_EMAILS = {
    "carlos.hernandez@vetmed.com",
    "mariana.lopez@vetmed.com",
    # Usuarios de prueba por membresía
    "basico@guiaa.vet",
    "profesional@guiaa.vet", 
    "premium@guiaa.vet",
}

def is_dev_user(email: str) -> bool:
    """Verifica si un email pertenece a un usuario de desarrollo"""
    return email.lower().strip() in DEV_EMAILS


async def _email_background(fn, *args, **kwargs) -> None:
    try:
        await asyncio.to_thread(fn, *args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] Notificación email: {exc}")


def validate_trial_consultations_limit(membership_type: Optional[str], consultations_remaining: int) -> bool:
    """
    Valida que usuarios sin membresía no tengan más de 3 consultas de prueba.
    Retorna True si es válido, lanza HTTPException si no.
    """
    if not membership_type and consultations_remaining > 3:
        raise HTTPException(
            status_code=400,
            detail="Los usuarios sin membresía solo pueden tener máximo 3 consultas de prueba."
        )
    return True


def generate_2fa_code():
    """Genera un código de 6 dígitos"""
    return "".join(secrets.choice(string.digits) for _ in range(6))


def generate_nonce():
    """Genera un nonce único"""
    return str(uuid.uuid4())


async def get_db_collection(collection_name: str):
    """Obtiene colección de memoria (para datos temporales)"""
    if collection_name not in MEMORY_DB:
        MEMORY_DB[collection_name] = {}
    return MEMORY_DB.get(collection_name, {})


async def insert_one_db(collection_name: str, data: dict):
    """Inserta un documento en memoria"""
    if collection_name not in MEMORY_DB:
        MEMORY_DB[collection_name] = {}
    doc_id = str(uuid.uuid4())
    stored = dict(data)
    stored["_id"] = doc_id
    stored["id"] = stored.get("id") or doc_id
    MEMORY_DB[collection_name][doc_id] = stored
    return clean_document(stored)


def clean_document(doc):
    """Devuelve una copia limpia del documento (sin _id ni referencias mutables)."""
    if doc and isinstance(doc, dict):
        cleaned = dict(doc)
        cleaned.pop("_id", None)
        return cleaned
    return doc


async def find_one_db(collection_name: str, query: dict):
    """Busca un documento en memoria"""
    if collection_name not in MEMORY_DB:
        MEMORY_DB[collection_name] = {}
    for doc in MEMORY_DB[collection_name].values():
        match = all(doc.get(k) == v for k, v in query.items())
        if match:
            return clean_document(doc)
    return None


async def find_many_db(collection_name: str, query: dict, sort=None, limit=None):
    """Busca múltiples documentos en memoria"""
    if collection_name not in MEMORY_DB:
        MEMORY_DB[collection_name] = {}
    results = []
    for doc in MEMORY_DB[collection_name].values():
        match = all(doc.get(k) == v for k, v in query.items())
        if match:
            results.append(clean_document(doc))
    if limit:
        results = results[:limit]
    return results


async def update_one_db(collection_name: str, query: dict, update: dict):
    """Actualiza un documento en memoria"""
    if collection_name not in MEMORY_DB:
        MEMORY_DB[collection_name] = {}
    for doc_id, doc in MEMORY_DB[collection_name].items():
        match = all(doc.get(k) == v for k, v in query.items())
        if match:
            MEMORY_DB[collection_name][doc_id].update(update)
            break


async def delete_one_db(collection_name: str, query: dict) -> bool:
    """Elimina un documento en memoria."""
    if collection_name not in MEMORY_DB:
        return False
    for doc_id, doc in list(MEMORY_DB[collection_name].items()):
        match = all(doc.get(k) == v for k, v in query.items())
        if match:
            del MEMORY_DB[collection_name][doc_id]
            return True
    return False


async def count_documents_db(collection_name: str, query: dict):
    """Cuenta documentos en memoria"""
    if collection_name not in MEMORY_DB:
        MEMORY_DB[collection_name] = {}
    count = 0
    for doc in MEMORY_DB[collection_name].values():
        match = all(doc.get(k) == v for k, v in query.items())
        if match:
            count += 1
    return count


# ============================================
# ENDPOINTS
# ============================================

# Manejar OPTIONS para todas las rutas (CORS preflight) - DEBE ESTAR PRIMERO
@app.options("/{full_path:path}")
async def options_handler(full_path: str, request: Request):
    """Maneja peticiones OPTIONS para CORS preflight"""
    # El middleware CORS ya maneja los headers, solo necesitamos responder 200
    return Response(status_code=200)

# Handlers OPTIONS específicos para rutas principales (asegurar que funcionen)
@app.options("/api/auth/login")
async def options_login():
    """Handler OPTIONS específico para login"""
    return Response(status_code=200)

@app.options("/api/auth/register")
async def options_register():
    """Handler OPTIONS específico para register"""
    return Response(status_code=200)

@app.options("/api/consultations")
async def options_consultations():
    """Handler OPTIONS para consultations"""
    return Response(status_code=200)

@app.options("/api/medical-images")
async def options_medical_images():
    """Handler OPTIONS para medical-images"""
    return Response(status_code=200)

@app.options("/api/clients")
async def options_clinic_clients():
    return Response(status_code=200)

@app.options("/api/patients")
async def options_clinic_patients():
    return Response(status_code=200)

@app.options("/api/appointments")
async def options_clinic_appointments():
    return Response(status_code=200)

@app.options("/api/organization")
async def options_clinic_organization():
    return Response(status_code=200)

@app.options("/api/reports/overview")
async def options_clinic_reports():
    return Response(status_code=200)

@app.options("/api/dashboard/overview")
async def options_clinic_dashboard():
    return Response(status_code=200)


@app.get("/")
async def root():
    return {
        "message": "Savant Vet API - Local Version",
        "version": "1.0.0",
        "database": "Supabase",
        "status": "running",
    }


@app.get("/health")
async def health_check():
    jwt_configured = True
    try:
        auth_security._jwt_secret()
    except RuntimeError:
        jwt_configured = False

    email_status = email_notifications.get_email_config_status()
    frontend_url = email_status.get("frontend_url") or ""
    is_production = os.getenv("RAILWAY_ENVIRONMENT") is not None or os.getenv("RENDER") is not None
    frontend_ok = (
        not is_production
        or frontend_url.startswith("https://guiaa.vet")
        or frontend_url.startswith("https://www.guiaa.vet")
    )

    return {
        "status": "healthy" if jwt_configured else "degraded",
        "jwt_configured": jwt_configured,
        "environment": "production" if is_production else "development",
        "frontend_url": frontend_url,
        "frontend_url_ok": frontend_ok,
        "email_configured": bool(email_status.get("configured")),
        "stripe_secret_configured": bool(STRIPE_API_KEY),
        "stripe_publishable_configured": bool(STRIPE_PUBLISHABLE_KEY),
        "meta_capi_enabled": meta_capi.is_meta_capi_enabled(),
        "headroom": _headroom_health_status(),
    }


def _headroom_health_status() -> Dict[str, Any]:
    try:
        from headroom_llm import get_status

        return get_status()
    except ImportError:
        return {"available": False, "enabled": False, "mode": "off"}


@app.on_event("startup")
async def startup_security_checks():
    try:
        auth_security._jwt_secret()
    except RuntimeError as exc:
        print(f"[CRITICAL] {exc}")


@app.get("/api/test/claude")
async def test_claude_connection():
    """Endpoint de prueba para verificar conexión con Claude/Anthropic"""
    # Verificar si la variable está en el sistema (producción) o en .env (desarrollo)
    env_key_from_system = os.getenv("ANTHROPIC_API_KEY", "")
    env_file_exists = os.path.exists(os.path.join(os.path.dirname(__file__), ".env"))
    
    result = {
        "api_key_configured": bool(ANTHROPIC_API_KEY),
        "api_key_length": len(ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else 0,
        "model": ANTHROPIC_MODEL,
        "client_initialized": anthropic_client is not None,
        "instructions_file_exists": os.path.exists(ANTHROPIC_INSTRUCTIONS_FILE) if ANTHROPIC_INSTRUCTIONS_FILE else False,
        "env_file_exists": env_file_exists,
        "env_key_in_system": bool(env_key_from_system),
        "test_status": "pending",
        "test_response": None,
        "error": None,
    }
    
    if not ANTHROPIC_API_KEY:
        result["test_status"] = "error"
        if env_key_from_system:
            result["error"] = "ANTHROPIC_API_KEY está en el sistema pero no se cargó correctamente"
        elif env_file_exists:
            result["error"] = "ANTHROPIC_API_KEY no configurada en backend/.env. Agrega: ANTHROPIC_API_KEY=sk-ant-api-..."
        else:
            result["error"] = "ANTHROPIC_API_KEY no configurada. En producción, configúrala en Railway/Render como variable de entorno. En desarrollo, crea backend/.env con: ANTHROPIC_API_KEY=sk-ant-api-..."
        return result
    
    try:
        # Prueba simple: enviar un mensaje de test
        test_message = "Responde solo con 'OK' si puedes leer esto."
        response = await send_llm_message(
            [{"type": "text", "text": test_message}]
        )
        result["test_status"] = "success"
        result["test_response"] = (response or "")[:200]  # Limitar a 200 chars
    except Exception as exc:
        result["test_status"] = "error"
        result["error"] = str(exc)
        import traceback
        result["traceback"] = traceback.format_exc()[:500]
    
    return result


@app.get("/api/test/supabase")
async def test_supabase_connection():
    """Verifica variables de Supabase y una consulta mínima a profiles."""
    url = os.getenv("SUPABASE_URL", "")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or ""
    result = {
        "supabase_url_configured": bool(url),
        "supabase_url_length": len(url),
        "supabase_url_host": url.replace("https://", "").split("/")[0] if url else None,
        "service_role_configured": bool(key),
        "service_role_length": len(key),
        "service_role_starts_with_eyJ": key.startswith("eyJ") if key else False,
        "test_status": "pending",
        "profiles_count": None,
        "error": None,
    }
    if not url or not key:
        result["test_status"] = "error"
        missing = []
        if not url:
            missing.append("SUPABASE_URL")
        if not key:
            missing.append("SUPABASE_SERVICE_ROLE_KEY")
        result["error"] = f"Faltan variables en Railway: {', '.join(missing)}"
        return result
    if not key.startswith("eyJ"):
        result["test_status"] = "error"
        result["error"] = (
            "SUPABASE_SERVICE_ROLE_KEY no parece válida (debe empezar con eyJ). "
            "¿Pegaste la anon key por error?"
        )
        return result
    try:
        from supabase_client import get_supabase_client

        client = get_supabase_client()
        resp = client.table("profiles").select("id", count="exact").limit(1).execute()
        result["test_status"] = "success"
        result["profiles_count"] = resp.count
    except Exception as exc:
        result["test_status"] = "error"
        result["error"] = str(exc)[:300]
    return result


async def send_support_chat_message(
    message: str,
    history: Optional[List[Dict[str, str]]] = None,
    context_view: Optional[str] = None,
) -> str:
    """
    Asistente de soporte para dudas de uso de la plataforma.
    Limita el contexto a preguntas operativas de la app (no análisis clínico).
    """
    if not ANTHROPIC_API_KEY:
        raise ValueError("ANTHROPIC_API_KEY no configurada")
    if Anthropic is None:
        raise ValueError("El paquete 'anthropic' no está instalado en el backend")

    global anthropic_client
    if anthropic_client is None:
        anthropic_client = Anthropic(api_key=ANTHROPIC_API_KEY)

    safe_history = history or []
    normalized_history: List[Dict[str, Any]] = []
    for item in safe_history[-6:]:
        role = (item.get("role") or "").strip().lower()
        content = (item.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        normalized_history.append(
            {
                "role": role,
                "content": [{"type": "text", "text": content[:1200]}],
            }
        )

    context_line = f"Vista actual: {context_view}" if context_view else "Vista actual: no especificada"
    system_prompt = (
        "Eres el asistente de soporte de GUIAA. "
        "Responde en español, de forma breve, clara y accionable. "
        "Ayuda únicamente con uso de la aplicación: login, registro, cédula, membresías, pagos, "
        "consultas, historial, configuración y errores de la plataforma. "
        "Si te piden análisis clínico veterinario o tratamiento médico, rechaza de forma breve y "
        "redirige a usar el flujo de consulta clínica dentro de la app. "
        "No inventes funciones inexistentes."
    )

    user_text = f"{context_line}\n\nPregunta del usuario:\n{message.strip()[:2000]}"
    messages_payload = normalized_history + [
        {"role": "user", "content": [{"type": "text", "text": user_text}]}
    ]

    def _call_support() -> str:
        create_kwargs: Dict[str, Any] = {
            "model": ANTHROPIC_MODEL,
            "max_tokens": min(ANTHROPIC_MAX_TOKENS, 900),
            **_anthropic_sampling_params(temperature=0.2),
            "system": system_prompt,
            "messages": messages_payload,
        }
        response = _create_with_sampling_fallback(
            anthropic_client.messages.create, create_kwargs
        )
        text_blocks = [
            block.text for block in response.content if getattr(block, "type", "") == "text"
        ]
        return ("".join(text_blocks).strip() or "No se pudo generar respuesta por el momento.")[:4000]

    try:
        return await asyncio.to_thread(_call_support)
    except APIStatusError as exc:
        print(f"[WARN] Soporte chat Anthropic: {exc}")
        raise RuntimeError(
            "No pude responder en este momento. Intenta de nuevo o crea un ticket de soporte."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Error en el asistente de soporte: {exc}") from exc


@app.post("/api/support/chat", response_model=SupportChatResponse)
async def support_chat(payload: SupportChatRequest):
    """Chatbot de soporte para dudas de la aplicación."""
    try:
        answer = await send_support_chat_message(
            message=payload.message,
            history=payload.history,
            context_view=payload.context_view,
        )
        return SupportChatResponse(answer=answer)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Error en chat de soporte: {exc}")


@app.post("/api/test/analysis")
async def test_analysis():
    """Endpoint de prueba para probar el análisis clínico completo con Claude"""
    if not ANTHROPIC_API_KEY:
        raise HTTPException(status_code=400, detail="ANTHROPIC_API_KEY no configurada")
    
    # El system prompt se toma exclusivamente desde instrucciones_veterinarias.txt

    # Caso de prueba simulado
    user_message = """Analiza el siguiente caso clínico:

**Especie**: Perro

**Datos del Paciente**:
- Nombre Mascota: Max
- Edad: 5 años
- Raza: Labrador
- Peso: 25 kg
- Sexo: Macho
- Motivo Consulta: Vómito y diarrea desde hace 2 días
- Síntomas: Vómito amarillo, diarrea líquida, letargo, pérdida de apetito
- Última Comida: Hace 24 horas
- Vacunas Vigentes: Sí
- Medicamentos Actuales: Ninguno

**Observaciones Clínicas del Veterinario**:
Paciente deshidratado leve (5%), mucosas pálidas, temperatura 38.5°C, abdomen tenso pero no doloroso a la palpación. No hay evidencia de cuerpo extraño en radiografía.

Por favor, genera un análisis clínico completo."""

    try:
        analysis_text = await send_llm_message(
            [{"type": "text", "text": user_message}],
        )
        
        return {
            "status": "success",
            "analysis": analysis_text,
            "model": ANTHROPIC_MODEL,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"[ERROR] test_analysis: {str(e)}")
        print(error_trace)
        raise HTTPException(status_code=500, detail=f"Error generando análisis: {str(e)}")


# ============================================
# AUTHENTICATION ENDPOINTS
# ============================================


def _flow_auth_fields(vet_id: str, email: str) -> dict:
    return auth_security.cedula_flow_fields(vet_id)


def _cedula_flow_response(
    veterinarian: dict,
    *,
    message: str,
    needs_upload: bool,
    **extra,
) -> dict:
    """Payload estándar para redirigir al flujo de verificación de cédula."""
    skip_count = int(veterinarian.get("cedula_skip_count") or 0)
    vet_id = veterinarian.get("id")
    email = (veterinarian.get("email") or "").strip()
    ced_status = (
        (veterinarian.get("cedula_verification_status") or "").strip()
        or CEDULA_STATUS_UNSUBMITTED
    )
    payload = {
        "status": "requires_cedula_flow",
        "veterinarian_id": vet_id,
        "email": email,
        "cedula_profesional": (veterinarian.get("cedula_profesional") or "").strip(),
        "expected_nombre": (veterinarian.get("nombre") or "").strip(),
        "needs_upload": needs_upload,
        "verification_status": ced_status,
        "message": message,
        "cedula_skip_count": skip_count,
        "can_skip": skip_count < 3,
        **_flow_auth_fields(vet_id, email),
    }
    payload.update(extra)
    return payload


def _require_vet_id(x_veterinarian_id: Optional[str] = None) -> str:
    return auth_security.resolve_authenticated_vet_id(x_veterinarian_id)


def _resolve_trial_survey_vet_id(
    x_veterinarian_id: Optional[str] = None,
    *,
    with_flag: bool = False,
):
    """
    Resuelve vet para encuesta trial.
    Si el JWT está muerto, permite x-veterinarian-id para liberar cuentas con plan/equipo.
    """
    try:
        vet_id = auth_security.resolve_authenticated_vet_id(x_veterinarian_id)
        return (vet_id, True) if with_flag else vet_id
    except HTTPException:
        header_id = (x_veterinarian_id or "").strip()
        if not header_id:
            raise HTTPException(
                status_code=401,
                detail="Sesión inválida o expirada",
            )
        return (header_id, False) if with_flag else header_id


def _require_consultation_owned(consultation_id: str, vet_id: str) -> dict:
    cons, err = get_consultation_by_id(consultation_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err}")
    if not cons:
        raise HTTPException(status_code=404, detail="Consulta no encontrada")
    if (cons.get("user_id") or "").strip() != vet_id.strip():
        raise HTTPException(
            status_code=403,
            detail="No autorizado para acceder a esta consulta",
        )
    return cons


def _require_payment_session_owned(transaction: dict, vet_id: str) -> None:
    owner = (transaction.get("veterinarian_id") or "").strip()
    if owner and owner != vet_id.strip():
        raise HTTPException(
            status_code=403,
            detail="No autorizado para esta transacción de pago",
        )


def _authenticate_login_profile(credentials: VeterinarianLogin) -> dict:
    """Valida email+contraseña o login legacy email+matrícula."""
    email = (credentials.email or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="Email requerido")

    profile, err = get_profile_by_email(email)
    if err:
        raise HTTPException(status_code=500, detail="Error de conexión con la base de datos")
    if not profile:
        raise HTTPException(status_code=401, detail="Credenciales inválidas")

    stored_hash = (profile.get("password_hash") or "").strip()
    password = (credentials.password or "").strip()

    if stored_hash:
        if not password:
            raise HTTPException(
                status_code=400,
                detail="Ingresa tu contraseña para continuar.",
            )
        if not password_auth.verify_password(password, stored_hash):
            raise HTTPException(status_code=401, detail="Credenciales inválidas")
        return profile

    cedula = normalize_professional_id(credentials.cedula_profesional or "")
    if not cedula:
        raise HTTPException(
            status_code=400,
            detail=(
                "Tu cuenta aún no tiene contraseña. "
                "Inicia sesión con email y matrícula profesional."
            ),
        )

    veterinarian, cred_err = get_profile_by_credentials(email, cedula)
    if cred_err:
        raise HTTPException(status_code=500, detail="Error de conexión con la base de datos")
    if not veterinarian:
        raise HTTPException(status_code=401, detail="Credenciales inválidas")
    return veterinarian


@app.post("/api/auth/register")
async def register_veterinarian(vet: VeterinarianRegister, request: Request):
    """Registra un nuevo veterinario"""

    rate_limit.check_rate_limit(request, "register", vet.email)

    phone = (vet.telefono or "").strip()
    phone_digits = re.sub(r"\D", "", phone)
    if len(phone_digits) < 8:
        raise HTTPException(
            status_code=400,
            detail="Ingresa un número de teléfono válido (mínimo 8 dígitos).",
        )

    # Verificar si ya existe por email
    existing, _ = get_profile_by_email(vet.email)
    if existing:
        raise HTTPException(status_code=400, detail="Email ya registrado")

    cedula_norm = normalize_professional_id(vet.cedula_profesional)
    if len(cedula_norm) < 3:
        raise HTTPException(
            status_code=400,
            detail="Ingresa un número de matrícula, licencia o registro profesional válido.",
        )

    # Verificar si ya existe por registro profesional
    existing_cedula, _ = get_profile_by_cedula(cedula_norm)
    if existing_cedula:
        raise HTTPException(status_code=400, detail="Este registro profesional ya está registrado")

    pais = (vet.profesional_pais or "MX").strip().upper()[:2]

    try:
        password_hash = password_auth.hash_password(vet.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=password_auth.PASSWORD_HASH_ERROR_MESSAGE,
        ) from exc

    # Verificar si es usuario de desarrollo (pasa verificación automáticamente)
    is_dev = is_dev_user(vet.email)
    initial_status = CEDULA_STATUS_VERIFIED if is_dev else CEDULA_STATUS_UNSUBMITTED
    
    # Crear veterinario
    # Nuevos usuarios reciben 3 consultas gratuitas (tipo premium) antes de verificar cuenta
    vet_data = {
        "id": str(uuid.uuid4()),
        "nombre": vet.nombre,
        "email": vet.email,
        "telefono": phone,
        "cedula_profesional": cedula_norm,
        "cedula_profesional_key": professional_id_key(cedula_norm),
        "profesional_pais": pais,
        "especialidad": vet.especialidad,
        "años_experiencia": vet.años_experiencia,
        "institucion": vet.institucion,
        "membership_type": None,  # Sin membresía hasta verificar cuenta
        "consultations_remaining": 3,  # 3 consultas gratuitas de prueba (tipo premium)
        "membership_expires": None,  # Sin expiración para consultas de prueba
        "created_at": datetime.now(timezone.utc).isoformat(),
        "two_factor_enabled": False,
        # Verificación de cédula (flujo obligatorio, excepto dev)
        "cedula_verification_status": initial_status,
        "cedula_document_url": None,
        "cedula_document_uploaded_at": datetime.now(timezone.utc).isoformat() if is_dev else None,
        "cedula_verification_checked_at": datetime.now(timezone.utc).isoformat() if is_dev else None,
        "cedula_verification_error": None,
        "cedula_sep_nombre": vet.nombre if is_dev else None,
        "cedula_sep_profesion": "Médico Veterinario Zootecnista" if is_dev else None,
        "cedula_skip_count": 0,  # Contador de veces que ha pospuesto la verificación
        "password_hash": password_hash,
        "account_kind": "veterinarian",
        "owner_sessions_remaining": 0,
    }

    # Guardar en Supabase
    result, err = upsert_profile(vet_data)
    if err:
        raise HTTPException(status_code=500, detail=f"Error guardando perfil: {err}")

    saved = result or vet_data
    result_data = auth_security.attach_auth_tokens(saved)

    if not is_dev:
        cedula_verification.maybe_send_cedula_upload_reminder(saved, force=True)
        asyncio.create_task(
            _email_background(email_notifications.notify_admins_new_registration, saved)
        )

    async def _track_meta_registration() -> None:
        await meta_capi.track_complete_registration_capi(
            veterinarian_id=vet_data["id"],
            email=vet.email,
            phone=vet.telefono,
            country=pais,
            request=request,
        )

    asyncio.create_task(_track_meta_registration())

    rate_limit.reset_rate_limit(request, "register", vet.email)
    return result_data


@app.get("/api/auth/invite/{token}")
async def get_organization_invite(token: str):
    """Vista previa pública de una invitación de equipo."""
    import clinic_db as _clinic_db

    invite, err = _clinic_db.get_invite_by_raw_token(token)
    if err or not invite:
        raise HTTPException(status_code=404, detail=err or "Invitación no encontrada")
    public = {k: v for k, v in invite.items() if not k.startswith("_")}
    return {"invite": public}


@app.post("/api/auth/register-invite")
async def register_with_organization_invite(body: InviteRegister, request: Request):
    """Paso 1: valida formulario + invita, envía OTP al email (aún no crea cuenta)."""
    import invite_registration as _invite_reg

    rate_limit.check_rate_limit(request, "register", body.token[:32])
    return await _invite_reg.start_invite_registration(
        body=body,
        get_profile_by_email=get_profile_by_email,
        is_dev_user=is_dev_user,
        normalize_professional_id=normalize_professional_id,
        professional_id_key=professional_id_key,
        get_profile_by_cedula=get_profile_by_cedula,
        generate_2fa_code=generate_2fa_code,
    )


@app.post("/api/auth/register-invite/verify")
async def verify_organization_invite_registration(
    body: InviteRegisterVerify, request: Request
):
    """Paso 2: OTP correcto → crea perfil, une al org y emite JWT."""
    import invite_registration as _invite_reg

    rate_limit.check_rate_limit(request, "register", (body.nonce or "")[:32] or "invite-verify")
    result = await _invite_reg.complete_invite_registration(
        nonce=body.nonce,
        code=body.code,
        get_profile_by_email=get_profile_by_email,
        get_profile=get_profile,
        upsert_profile=upsert_profile,
        is_dev_user=is_dev_user,
        with_team_membership=_with_team_membership,
        email_background=_email_background,
    )
    rate_limit.reset_rate_limit(request, "register", (body.nonce or "")[:32] or "invite-verify")
    return result


@app.post("/api/auth/register-invite/resend-code")
async def resend_organization_invite_registration_code(
    body: InviteRegisterResend, request: Request
):
    """Reenvía OTP y rota el nonce de verificación."""
    import invite_registration as _invite_reg

    rate_limit.check_rate_limit(request, "register", (body.nonce or "")[:32] or "invite-resend")
    return await _invite_reg.resend_invite_registration_code(
        nonce=body.nonce,
        generate_2fa_code=generate_2fa_code,
    )


@app.post("/api/auth/login")
async def login_veterinarian(credentials: VeterinarianLogin, request: Request):
    """Login de veterinario"""

    rate_limit.check_rate_limit(request, "login", credentials.email)

    email = (credentials.email or "").strip().lower()
    veterinarian = _authenticate_login_profile(credentials)

    import account_access as _account_access

    # Dueños B2C: sin flujo de cédula ni 2FA clínico.
    if _account_access.is_pet_owner(veterinarian):
        rate_limit.reset_rate_limit(request, "login", email)
        if isinstance(veterinarian, dict):
            veterinarian.pop("_id", None)
            veterinarian = password_auth.strip_sensitive_profile_fields(veterinarian)
        return auth_security.attach_auth_tokens(veterinarian)

    # Usuario de desarrollo: auto-verificar si no está verificado
    is_dev = is_dev_user(email)
    ced_status = (veterinarian.get("cedula_verification_status") or "").strip() or CEDULA_STATUS_UNSUBMITTED
    
    if is_dev and ced_status != CEDULA_STATUS_VERIFIED:
        # Auto-verificar usuario de desarrollo
        update_fields = {
            "cedula_verification_status": CEDULA_STATUS_VERIFIED,
            "cedula_verification_checked_at": datetime.now(timezone.utc).isoformat(),
            "cedula_sep_nombre": veterinarian.get("nombre") or "Carlos Hernandez",
            "cedula_sep_profesion": "Médico Veterinario Zootecnista",
        }
        if not veterinarian.get("cedula_document_uploaded_at"):
            update_fields["cedula_document_uploaded_at"] = datetime.now(timezone.utc).isoformat()
        err_upd = update_profile(veterinarian["id"], update_fields)
        if not err_upd:
            veterinarian.update(update_fields)
            ced_status = CEDULA_STATUS_VERIFIED  # Forzar status verificado
            print(f"[DEV] Auto-verificación aplicada para {email}")

    # Gating: manejar estados de verificación de cédula
    if ced_status != CEDULA_STATUS_VERIFIED:
        needs_upload = not bool(veterinarian.get("cedula_document_url"))
        skip_count = int(veterinarian.get("cedula_skip_count") or 0)

        # Si fue rechazada, bloquear y pedir reintento (corregir nombre/cedula o re-subir)
        if ced_status == CEDULA_STATUS_REJECTED:
            msg = "Tu registro profesional fue rechazado. Revisa tus datos y vuelve a intentar."
            return _cedula_flow_response(
                veterinarian,
                message=msg,
                needs_upload=True,
                verification_status=ced_status,
                can_skip=False,
            )

        # Sin documento / sin enviar: primera vez → flujo cédula; tras posponer → acceso temporal
        if needs_upload or ced_status == CEDULA_STATUS_UNSUBMITTED:
            if skip_count >= 3:
                return _cedula_flow_response(
                    veterinarian,
                    message=(
                        "Has alcanzado el límite de 3 posposiciones. "
                        "Debes completar la verificación de tu registro profesional."
                    ),
                    needs_upload=True,
                    verification_status=ced_status,
                    can_skip=False,
                )
            if skip_count == 0:
                cedula_verification.maybe_send_cedula_upload_reminder(veterinarian)
                msg = "Debes subir tu documento de registro profesional para continuar."
                return _cedula_flow_response(
                    veterinarian,
                    message=msg,
                    needs_upload=True,
                    verification_status=ced_status,
                )
            # skip_count 1 o 2: permitir login para usar consultas / diagnóstico
            veterinarian["cedula_verification_status"] = ced_status
            veterinarian["cedula_skip_count"] = skip_count

        # Si está PENDING pero ya hay documento, permitir login y dejar la cuenta en revisión.
        elif ced_status == CEDULA_STATUS_PENDING and veterinarian.get("cedula_document_url"):
            veterinarian["cedula_verification_status"] = CEDULA_STATUS_PENDING
            veterinarian["cedula_verification_message"] = (
                "Tu registro profesional está en revisión. Puedes continuar mientras lo validamos."
            )
        elif skip_count >= 3:
            return _cedula_flow_response(
                veterinarian,
                message="Necesitamos completar la verificación de tu registro profesional.",
                needs_upload=needs_upload,
                verification_status=ced_status,
                can_skip=False,
            )

    # Si tiene 2FA habilitado, generar código
    if veterinarian.get("two_factor_enabled", False):
        code = generate_2fa_code()
        nonce = generate_nonce()

        # Guardar código temporalmente
        await insert_one_db(
            "temp_2fa_codes",
            {
                "nonce": nonce,
                "code": code,
                "veterinarian_id": veterinarian["id"],
                "attempts": 0,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "expires_at": (
                    datetime.now(timezone.utc) + timedelta(minutes=10)
                ).isoformat(),
            },
        )

        asyncio.create_task(
            _email_background(
                email_notifications.notify_user_2fa_code,
                veterinarian,
                code,
            )
        )

        return {
            "status": "pending_2fa",
            "nonce": nonce,
            "message": "Enviamos un código de verificación a tu email.",
        }

    rate_limit.reset_rate_limit(request, "login", email)
    if isinstance(veterinarian, dict):
        veterinarian.pop("_id", None)
        try:
            import presence as presence_mod

            last_seen, _ = presence_mod.touch_last_seen(str(veterinarian.get("id") or ""))
            if last_seen:
                veterinarian["last_seen"] = last_seen
        except Exception:  # noqa: BLE001
            pass
        veterinarian = _with_team_membership(veterinarian)
    return auth_security.attach_auth_tokens(veterinarian)


@app.post("/api/auth/set-password")
async def set_account_password(
    body: SetPasswordRequest,
    x_veterinarian_id: str = Header(None),
):
    """Establece o cambia la contraseña de la cuenta autenticada."""
    vet_id = _require_vet_id(x_veterinarian_id)
    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error obteniendo perfil: {err}")
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil no encontrado")

    stored_hash = (profile.get("password_hash") or "").strip()
    if stored_hash:
        current = (body.current_password or "").strip()
        if not current:
            raise HTTPException(
                status_code=400,
                detail="Ingresa tu contraseña actual para cambiarla.",
            )
        if not password_auth.verify_password(current, stored_hash):
            raise HTTPException(status_code=401, detail="Contraseña actual incorrecta")

    try:
        new_hash = password_auth.hash_password(body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=password_auth.PASSWORD_HASH_ERROR_MESSAGE,
        ) from exc

    err_up = update_profile(vet_id, {"password_hash": new_hash})
    if err_up:
        raise HTTPException(status_code=500, detail=f"Error guardando contraseña: {err_up}")

    return {"status": "ok", "message": "Contraseña actualizada correctamente."}


@app.post("/api/auth/verify-2fa")
async def verify_2fa(verification: TwoFactorVerify, request: Request):
    """Verifica código 2FA"""

    rate_limit.check_rate_limit(request, "verify-2fa", verification.nonce)

    temp_code = await find_one_db("temp_2fa_codes", {"nonce": verification.nonce})

    if not temp_code:
        raise HTTPException(status_code=404, detail="Código no encontrado o expirado")

    expires_at = datetime.fromisoformat(temp_code["expires_at"])
    if datetime.now(timezone.utc) > expires_at:
        await delete_one_db("temp_2fa_codes", {"nonce": verification.nonce})
        raise HTTPException(status_code=401, detail="Código expirado")

    if temp_code["code"] != verification.code.strip():
        attempts = int(temp_code.get("attempts") or 0) + 1
        if attempts >= 5:
            await delete_one_db("temp_2fa_codes", {"nonce": verification.nonce})
            raise HTTPException(
                status_code=401,
                detail="Demasiados intentos fallidos. Inicia sesión de nuevo.",
            )
        await update_one_db(
            "temp_2fa_codes",
            {"nonce": verification.nonce},
            {"attempts": attempts},
        )
        raise HTTPException(status_code=401, detail="Código inválido")

    await delete_one_db("temp_2fa_codes", {"nonce": verification.nonce})

    veterinarian, err = get_profile(temp_code["veterinarian_id"])

    if err or not veterinarian:
        raise HTTPException(status_code=404, detail="Veterinario no encontrado")

    rate_limit.reset_rate_limit(request, "verify-2fa", verification.nonce)
    if isinstance(veterinarian, dict):
        veterinarian.pop("_id", None)
        try:
            import presence as presence_mod

            last_seen, _ = presence_mod.touch_last_seen(str(veterinarian.get("id") or ""))
            if last_seen:
                veterinarian["last_seen"] = last_seen
        except Exception:  # noqa: BLE001
            pass
        veterinarian = _with_team_membership(veterinarian)
    return auth_security.attach_auth_tokens(veterinarian)


@app.get("/api/auth/profile")
async def get_current_profile(x_veterinarian_id: str = Header(None)):
    """Obtiene el perfil actualizado del veterinario autenticado"""
    vet_id = _require_vet_id(x_veterinarian_id)

    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error obteniendo perfil: {err}")
    
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil no encontrado")
    
    if isinstance(profile, dict):
        profile = password_auth.strip_sensitive_profile_fields(profile)

    enriched = _with_team_membership(profile)
    if isinstance(enriched, dict):
        enriched["platform_admin"] = auth_security.is_platform_admin_profile(enriched)
    return enriched


@app.get("/api/trial-survey/status")
async def get_trial_survey_status(x_veterinarian_id: str = Header(None)):
    """Estado de la encuesta post-prueba y oferta Premium con cupón."""
    vet_id = _resolve_trial_survey_vet_id(x_veterinarian_id)
    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error obteniendo perfil: {err}")
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil no encontrado")
    return trial_survey.build_trial_survey_status(_with_team_membership(profile))


@app.post("/api/trial-survey")
async def submit_trial_survey(
    payload: TrialSurveySubmit,
    x_veterinarian_id: str = Header(None),
):
    """Guarda encuesta al agotar las 3 consultas de prueba."""
    vet_id, session_ok = _resolve_trial_survey_vet_id(x_veterinarian_id, with_flag=True)
    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error obteniendo perfil: {err}")
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil no encontrado")

    effective = _with_team_membership(profile)

    if effective.get("trial_survey_completed_at") or profile.get("trial_survey_completed_at"):
        status = trial_survey.build_trial_survey_status(effective)
        return {
            **status,
            "message": "Ya habías completado la encuesta.",
            "completed_at": status.get("completed_at")
            or profile.get("trial_survey_completed_at"),
        }

    # Miembros con plan del consultorio / plan activo: no bloquear aunque el JWT esté muerto.
    if effective.get("membership_source") == "organization" or (
        effective.get("membership_type") or ""
    ).strip():
        from datetime import datetime, timezone

        fields = {
            "trial_survey_completed_at": datetime.now(timezone.utc).isoformat(),
        }
        err_upd = update_profile(vet_id, fields)
        if err_upd:
            raise HTTPException(
                status_code=500,
                detail=f"Error guardando encuesta: {err_upd}",
            )
        updated = {**effective, **fields}
        status = trial_survey.build_trial_survey_status(updated)
        return {
            **status,
            "message": "Cuenta de equipo: encuesta no requerida.",
            "skipped": True,
            "completed_at": fields["trial_survey_completed_at"],
            "membership_type": updated.get("membership_type"),
            "consultations_remaining": updated.get("consultations_remaining"),
            "membership_source": updated.get("membership_source"),
        }

    # Encuesta real de trial: sí requiere sesión válida.
    if not session_ok:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")

    if not trial_survey.trial_survey_pending(effective):
        raise HTTPException(
            status_code=403,
            detail="La encuesta solo está disponible al agotar tus 3 consultas de prueba.",
        )

    try:
        trial_survey.validate_survey_submission(payload.rating, payload.comment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    fields = trial_survey.survey_fields_from_submission(payload.rating, payload.comment)
    err_upd = update_profile(vet_id, fields)
    if err_upd:
        raise HTTPException(
            status_code=500,
            detail=f"Error guardando encuesta: {err_upd}",
        )

    updated = {**effective, **fields}
    status = trial_survey.build_trial_survey_status(updated)
    return {
        **status,
        "message": "Gracias por tu retroalimentación.",
        "completed_at": fields.get("trial_survey_completed_at"),
    }


# ============================================
# CÉDULA PROFESIONAL ENDPOINTS
# ============================================

def _name_matches(expected: str, actual: str) -> bool:
    e = _norm_text(expected)
    a = _norm_text(actual)
    if not e or not a:
        return False
    if e == a:
        return True
    e_tokens = {t for t in e.split(" ") if t}
    a_tokens = {t for t in a.split(" ") if t}
    # tolerante a orden y a tokens faltantes (p.ej. sin segundo nombre)
    return e_tokens.issubset(a_tokens) or a_tokens.issubset(e_tokens)


@app.post("/api/cedula/upload", response_model=CedulaUploadResponse)
async def upload_cedula_document(
    file: UploadFile = File(...),
    x_veterinarian_id: str = Header(None),
):
    vet_id = _require_vet_id(x_veterinarian_id)

    max_bytes = DEFAULT_CEDULA_MAX_BYTES
    try:
        env_max = os.getenv("CEDULA_MAX_BYTES", "").strip()
        if env_max:
            max_bytes = int(env_max)
    except Exception:
        max_bytes = DEFAULT_CEDULA_MAX_BYTES

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Archivo vacío")
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail="Archivo demasiado grande")

    media_type = _resolve_cedula_upload_media_type(file, data)
    if media_type not in ALLOWED_CEDULA_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Tipo de archivo no permitido. Sube PDF, JPG o PNG.",
        )

    ext = ALLOWED_CEDULA_CONTENT_TYPES[media_type]
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = f"user-{vet_id}/cedula/cedula-{ts}{ext}"

    public_url, err_up = upload_bytes_to_storage("uploads", path, data, media_type)
    if err_up or not public_url:
        raise HTTPException(status_code=500, detail=f"Error subiendo archivo: {err_up or 'desconocido'}")

    now = datetime.now(timezone.utc).isoformat()
    err = update_profile(
        vet_id,
        {
            "cedula_document_url": public_url,
            "cedula_document_uploaded_at": now,
            "cedula_verification_status": CEDULA_STATUS_PENDING,
            "cedula_verification_error": None,
        },
    )
    if err:
        raise HTTPException(status_code=500, detail=f"Error actualizando perfil: {err}")

    return CedulaUploadResponse(
        status="ok",
        cedula_document_url=public_url,
        message="Documento recibido. Continúa con la verificación de tu registro profesional.",
    )


@app.post("/api/cedula/verify", response_model=CedulaVerifyResponse)
async def verify_cedula(
    payload: CedulaVerifyRequest,
    x_veterinarian_id: str = Header(None),
):
    vet_id = _require_vet_id(x_veterinarian_id)
    if payload.veterinarian_id and payload.veterinarian_id.strip() != vet_id:
        raise HTTPException(status_code=403, detail="La identidad no coincide con la sesión")

    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error perfil: {err}")
    if not profile:
        raise HTTPException(status_code=404, detail="Veterinario no encontrado")

    cedula = normalize_professional_id(payload.cedula_profesional or "")
    if not cedula:
        raise HTTPException(status_code=400, detail="Registro profesional requerido")

    stored_key = profile.get("cedula_profesional_key") or professional_id_key(
        profile.get("cedula_profesional") or ""
    )
    if stored_key != professional_id_key(cedula):
        raise HTTPException(status_code=400, detail="El registro no coincide con el perfil")

    expected_name = (payload.expected_nombre or profile.get("nombre") or "").strip()
    if not expected_name:
        raise HTTPException(status_code=400, detail="Nombre requerido para validar")
    if expected_name != (profile.get("nombre") or "").strip():
        update_profile(vet_id, {"nombre": expected_name})

    result = await cedula_verification.verify_profile_cedula(vet_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Error de verificación")

    verification_status = result.get("verification_status") or CEDULA_STATUS_PENDING
    response = CedulaVerifyResponse(
        status="ok",
        verification_status=verification_status,
        sep_nombre=result.get("sep_nombre"),
        sep_profesion=result.get("sep_profesion"),
        message=result.get("message") or "Verificación procesada.",
    )

    # Tras verify pendiente/aprobado: emitir JWT para entrar sin re-login frágil.
    if verification_status in (CEDULA_STATUS_VERIFIED, CEDULA_STATUS_PENDING):
        fresh, _ = get_profile(vet_id)
        token_payload = auth_security.attach_auth_tokens(
            _with_team_membership(fresh or profile)
        )
        response.access_token = token_payload.get("access_token")
        response.token_type = token_payload.get("token_type")
        response.expires_in = token_payload.get("expires_in")
        response.id = token_payload.get("id") or vet_id
        response.email = token_payload.get("email")
        response.nombre = token_payload.get("nombre")
        response.veterinarian_id = vet_id

    return response


@app.post("/api/cedula/skip")
async def skip_cedula_verification(
    x_veterinarian_id: str = Header(None),
):
    """Permite al usuario posponer la verificación de registro profesional (máximo 3 veces)"""
    vet_id = _require_vet_id(x_veterinarian_id)

    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error perfil: {err}")
    if not profile:
        raise HTTPException(status_code=404, detail="Veterinario no encontrado")
    
    skip_count = profile.get("cedula_skip_count", 0)
    
    # Verificar que no haya excedido el límite
    if skip_count >= 3:
        raise HTTPException(
            status_code=403,
            detail="Has alcanzado el límite de 3 posposiciones. Debes completar la verificación de tu registro profesional.",
        )
    
    # Incrementar contador
    new_skip_count = skip_count + 1
    err_upd = update_profile(
        vet_id,
        {
            "cedula_skip_count": new_skip_count,
        },
    )
    
    if err_upd:
        raise HTTPException(status_code=500, detail=f"Error actualizando perfil: {err_upd}")

    if cedula_verification.profile_needs_cedula_document(profile):
        cedula_verification.maybe_send_cedula_upload_reminder(profile, force=True)

    payload = {
        "status": "ok",
        "cedula_skip_count": new_skip_count,
        "remaining_skips": 3 - new_skip_count,
        "message": f"Puedes verificar tu registro después. Te quedan {3 - new_skip_count} posposiciones restantes." if new_skip_count < 3 else "Esta fue tu última posposición. Debes completar la verificación la próxima vez.",
    }

    # Con 1–2 skips el login permite entrar; emitir JWT aquí evita fallar sin contraseña en memoria.
    if new_skip_count < 3:
        fresh, _ = get_profile(vet_id)
        token_payload = auth_security.attach_auth_tokens(
            _with_team_membership(fresh or profile)
        )
        payload["access_token"] = token_payload.get("access_token")
        payload["token_type"] = token_payload.get("token_type")
        payload["expires_in"] = token_payload.get("expires_in")
        payload["id"] = token_payload.get("id") or vet_id
        payload["email"] = token_payload.get("email")
        payload["nombre"] = token_payload.get("nombre")
        payload["veterinarian_id"] = vet_id

    return payload


def _with_team_membership(profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Aplica membresía del dueño del consultorio a miembros del equipo."""
    if not profile:
        return {}
    try:
        import clinic_db as _clinic_db
        from membership_access import annotate_premium_features_flag

        return annotate_premium_features_flag(
            _clinic_db.apply_team_membership_overlay(profile)
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] overlay membresía equipo: {exc}")
        try:
            from membership_access import annotate_premium_features_flag

            return annotate_premium_features_flag(dict(profile))
        except Exception:  # noqa: BLE001
            return dict(profile)


CREDIT_POLICY_ON_ANALYSIS = "on_analysis"


def _consultation_bill_to_id(profile: Dict[str, Any]) -> str:
    try:
        import clinic_db as _clinic_db

        return _clinic_db.resolve_consultation_billing_profile_id(profile)
    except Exception:  # noqa: BLE001
        return str(profile.get("id") or "")


def _claim_analysis_credit(
    bill_to_id: str,
    expected_remaining: int,
) -> Tuple[Optional[int], Optional[str]]:
    """Reserva un cupo CDS con compare-and-set para evitar dobles consumos."""
    if expected_remaining <= 0:
        return (
            None,
            "No tienes consultas disponibles. Por favor, suscríbete a un plan de membresía para continuar.",
        )
    new_remaining, err = debit_consultation_credit(bill_to_id, expected_remaining)
    if err:
        return (None, f"Error descontando consulta: {err}")
    if new_remaining is None:
        return (
            None,
            "Tu cupo cambió mientras se generaba el análisis. Actualiza e intenta de nuevo.",
        )
    return (new_remaining, None)


# ============================================
# ANIMAL CATEGORIES
# ============================================


@app.get("/api/animal-categories")
async def get_animal_categories(x_veterinarian_id: str = Header(None)):
    """Obtiene categorías de animales filtradas según membresía"""
    vet_id = _require_vet_id(x_veterinarian_id)
    all_categories = [{"id": key, **value} for key, value in ANIMAL_CATEGORIES.items()]
    for cat in all_categories:
        if cat.get("id") == "hamsters":
            cat["icon"] = "🐭"
        if cat.get("id") == "cuyos":
            cat["icon"] = "🐹"

    profile, err = get_profile(vet_id)
    if err or not profile:
        # Perfil no encontrado: no exponer multiespecie por defecto
        filtered_categories = filter_categories_for_plan(
            all_categories,
            {"membership_type": "basic", "consultations_remaining": 0},
        )
        return {"categories": filtered_categories}

    user_email = profile.get("email", "")
    has_unlimited = has_unlimited_consultations(user_email) if user_email else False
    filtered_categories = filter_categories_for_plan(
        all_categories,
        _with_team_membership(profile),
        has_unlimited=has_unlimited,
        is_platform_admin=auth_security.is_platform_admin_profile(profile),
    )

    return {"categories": filtered_categories}


# ============================================
# CONSULTATIONS
# ============================================


def _coerce_analysis_text(value: Any) -> Optional[str]:
    """Normaliza analysis cuando Supabase o datos legacy lo guardan como objeto."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("text", "analysis", "ai_analysis", "detailed_analysis", "content"):
            nested = value.get(key)
            if isinstance(nested, str) and nested.strip():
                return nested
        try:
            import json

            return json.dumps(value, ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            return str(value)
    if isinstance(value, list):
        return "\n".join(str(item) for item in value if item is not None)
    return str(value)


def _serialize_consultation(row: Dict[str, Any]) -> Dict[str, Any]:
    payload = row.get("payload") or {}
    form_data = payload.get("form_data") or {}
    
    # Extraer campos de form_data al nivel superior para compatibilidad con el frontend
    result = {
        "id": row.get("id"),
        "veterinarian_id": row.get("user_id"),
        "patient_id": row.get("patient_id"),
        "client_id": row.get("client_id"),
        "category": payload.get("category"),
        "especie": payload.get("category"),  # Alias para compatibilidad
        "form_data": form_data,
        "detalle_paciente": payload.get("detalle_paciente"),
        "analysis": _coerce_analysis_text(row.get("analysis")),
        "status": row.get("status"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "rating": row.get("rating") if row.get("rating") is not None else payload.get("rating"),
        # Campos aplanados de form_data para acceso directo
        "nombre_mascota": form_data.get("nombre_mascota"),
        "nombre_dueño": form_data.get("nombre_dueño") or form_data.get("nombre_dueno"),
        "raza": form_data.get("raza"),
        "edad": form_data.get("edad"),
        "sexo": form_data.get("sexo"),
        "peso": form_data.get("peso"),
        "motivo_consulta": form_data.get("motivo_consulta"),
        "sintomas": form_data.get("sintomas"),
        "estado_reproductivo": form_data.get("estado_reproductivo"),
        "condicion_corporal": form_data.get("condicion_corporal"),
        "alimentacion": form_data.get("alimentacion") or form_data.get("dieta"),
        "vacunas_vigentes": form_data.get("vacunas_vigentes"),
        "parametros_vitales": payload.get("parametros_vitales"),
        "imagenes_videos": payload.get("imagenes_videos"),
        "laboratorio_estudios": payload.get("laboratorio_estudios"),
        "ambiente_manejo": payload.get("ambiente_manejo"),
        "notas_adicionales": payload.get("notas_adicionales"),
        "medical_images": payload.get("medical_images") or [],
    }
    return result


@app.post("/api/consultations")
async def create_consultation(
    payload: ConsultationStageOne,
    x_veterinarian_id: str = Header(None),
):
    """Crea una consulta en etapa 1 (anamnesis) usando Supabase"""

    vet_id = _require_vet_id(x_veterinarian_id)
    if payload.veterinarian_id and payload.veterinarian_id.strip() != vet_id:
        raise HTTPException(status_code=403, detail="La identidad no coincide con la sesión")
    # Asegurar perfil
    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error perfil: {err}")

    if profile:
        import account_access as _account_access

        _account_access.require_veterinarian_account(profile)

    if not profile:
        if vet_id.startswith("dev-"):
            seed_profile = {
                "id": vet_id,
                "email": f"{vet_id}@example.com",
                "nombre": "Desarrollador",
                "membership_type": "premium",
                "consultations_remaining": 150,
                "membership_expires": (datetime.now(timezone.utc) + timedelta(days=365)).isoformat(),
            }
            _, err_up = upsert_profile(seed_profile)
            if err_up:
                raise HTTPException(status_code=500, detail=f"Error creando perfil: {err_up}")
            profile = seed_profile
        else:
            # Usuario sin cuenta - redirigir al registro
            raise HTTPException(
                status_code=401,
                detail="No tienes una cuenta. Por favor, regístrate primero para usar el servicio."
            )

    # Recepción no crea consultas CDS
    try:
        import clinic_db as _clinic_db

        org_member, _ = _clinic_db.get_member_by_profile(vet_id)
        if org_member and (org_member.get("role") or "") == "receptionist":
            raise HTTPException(
                status_code=403,
                detail="El rol de recepción no puede crear consultas CDS. Usa agenda, dueños y pacientes.",
            )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] No se pudo validar rol org en consulta: {exc}")

    billing_profile = _with_team_membership(profile)

    # Verificar membresía o consultas de prueba (cupo del consultorio si es equipo)
    membership_type = billing_profile.get("membership_type")
    remaining = int(billing_profile.get("consultations_remaining") or 0)
    user_email = profile.get("email", "")
    
    # Verificar si el usuario tiene consultas ilimitadas
    has_unlimited = has_unlimited_consultations(user_email) if user_email else False
    
    # Si tiene consultas ilimitadas, tratarlo como premium
    if has_unlimited:
        membership_type = "premium"
    
    # Validar que usuarios sin membresía no tengan más de 3 consultas
    validate_trial_consultations_limit(membership_type, remaining)
    
    # Si tiene consultas de prueba (remaining > 0 pero sin membership_type), permitir como premium
    has_trial_consultations = not membership_type and remaining > 0
    
    # NO dar consultas automáticamente - solo se dan al registrarse
    # Si no tiene membresía ni consultas, redirigir a comprar membresía
    if not membership_type and not has_trial_consultations:
        raise HTTPException(
            status_code=403,
            detail="Has agotado tus 3 consultas de prueba. Por favor, suscríbete a un plan de membresía para continuar usando el servicio."
        )

    # Si tiene membresía, verificar que no esté expirada (excepto si tiene consultas ilimitadas)
    if membership_type and not has_unlimited:
        membership_type = membership_type.lower()
        membership_expires = billing_profile.get("membership_expires")
        if membership_expires:
            try:
                if isinstance(membership_expires, str):
                    expiry = datetime.fromisoformat(membership_expires.replace('Z', '+00:00'))
                else:
                    expiry = membership_expires
                if expiry < datetime.now(timezone.utc):
                    raise HTTPException(
                        status_code=403,
                        detail="Tu membresía ha expirado. Por favor, renueva tu suscripción para continuar."
                    )
            except (ValueError, TypeError) as e:
                # Si hay error parseando la fecha, continuar pero loguear
                print(f"[WARN] Error parseando membership_expires para {vet_id}: {e}")
    elif membership_type:
        # Si tiene consultas ilimitadas, asegurar que membership_type esté en minúsculas
        membership_type = membership_type.lower()

    validate_consultation_category(
        billing_profile,
        payload.category,
        has_unlimited=has_unlimited,
        is_platform_admin=auth_security.is_platform_admin_profile(profile),
    )

    # Verificar consultas disponibles. Premium también tiene cupo (150/mes);
    # solo la allowlist interna es ilimitada.
    if not has_unlimited and remaining <= 0:
        if has_trial_consultations or not membership_type:
            raise HTTPException(
                status_code=403,
                detail="Has agotado tus 3 consultas de prueba. Por favor, suscríbete a un plan de membresía para continuar usando el servicio."
            )
        raise HTTPException(
            status_code=403,
            detail="No tienes consultas disponibles. Por favor, renueva tu membresía o compra créditos adicionales."
        )

    consultation_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    payload_json = {
        "category": payload.category,
        "form_data": payload.consultation_data,
        "credit": {"policy": CREDIT_POLICY_ON_ANALYSIS, "charged_at": None},
    }

    new_row = {
        "id": consultation_id,
        "user_id": vet_id,
        "payload": payload_json,
        "status": "draft",
        "created_at": created_at,
    }

    org_id = payload.organization_id
    if not org_id:
        try:
            import clinic_db as _clinic_db
            org_ctx, _org_err = _clinic_db.ensure_organization_for_profile(vet_id)
            if org_ctx:
                org = org_ctx.get("organization") or {}
                org_id = org.get("id") or (org_ctx.get("membership") or {}).get("organization_id")
        except Exception:
            org_id = None

    if org_id:
        new_row["organization_id"] = org_id
    if payload.client_id:
        new_row["client_id"] = payload.client_id
    if payload.patient_id:
        new_row["patient_id"] = payload.patient_id
    if payload.appointment_id:
        new_row["appointment_id"] = payload.appointment_id

    inserted, err_ins = insert_consultation(new_row)
    if err_ins and any(k in err_ins for k in ("organization_id", "client_id", "patient_id", "appointment_id")):
        for key in ("organization_id", "client_id", "patient_id", "appointment_id"):
            new_row.pop(key, None)
        inserted, err_ins = insert_consultation(new_row)
    if err_ins:
        raise HTTPException(status_code=500, detail=f"Error guardando consulta: {err_ins}")

    # El cupo se descuenta en /analyze cuando el análisis termina bien,
    # no al crear el borrador.
    serialized = _serialize_consultation(inserted or new_row)
    trial_survey_due = (
        not has_unlimited
        and not membership_type
        and remaining <= 0
        and not billing_profile.get("trial_survey_completed_at")
        and billing_profile.get("membership_source") != "organization"
    )
    if isinstance(serialized, dict):
        serialized["trial_survey_due"] = trial_survey_due

    # Sync clinical chart when consultation is linked to a patient
    if payload.patient_id and org_id:
        try:
            import clinic_db as _cdb
            from clinical_chart_sync import extract_chart_patch_from_form_data, extract_weight_kg

            chart_patch = extract_chart_patch_from_form_data(
                payload.category,
                payload.consultation_data,
                consultation_id=consultation_id,
            )
            weight = extract_weight_kg(payload.consultation_data)
            _cdb.merge_patient_clinical_chart(
                payload.patient_id,
                org_id,
                chart_patch,
                weight_kg=weight,
            )
        except Exception as sync_exc:  # noqa: BLE001
            print(f"[WARN] clinical_chart sync on create: {sync_exc}")

    return serialized


@app.get("/api/stripe/config")
async def get_stripe_config():
    """Obtiene la configuración de Stripe (clave pública)"""
    return {
        "publishable_key": STRIPE_PUBLISHABLE_KEY if STRIPE_PUBLISHABLE_KEY else None,
        "publishable_key_configured": bool(STRIPE_PUBLISHABLE_KEY),
        "secret_key_configured": bool(STRIPE_API_KEY),
        "webhook_secret_configured": bool(STRIPE_WEBHOOK_SECRET),
        "stripe_sdk_available": stripe is not None,
        "mode": "test" if STRIPE_API_KEY and "sk_test" in STRIPE_API_KEY else ("live" if STRIPE_API_KEY and "sk_live" in STRIPE_API_KEY else None),
        "currency": "mxn",
        "locale": "es",
        "oxxo_enabled": is_oxxo_enabled(),
        "payment_methods_mexico": stripe_payment_method_types("mxn", "MX"),
        "payment_methods_latam": stripe_payment_method_types("mxn", "CO"),
        "premium_promotion_codes_enabled": is_membership_promotion_codes_enabled(),
        "premium_promotion_code_label": premium_promotion_code_label(),
        "premium_promotion_auto_apply": is_auto_apply_premium_promo_enabled(),
    }


@app.get("/api/stripe/promo-status")
async def get_stripe_promo_status():
    """Diagnóstico: ¿se puede resolver y aplicar el cupón Premium en Stripe?"""
    if not stripe or not STRIPE_API_KEY:
        return {
            "ok": False,
            "error": "stripe_not_configured",
            "inspect": inspect_premium_promotion_status(None),
        }

    stripe.api_key = STRIPE_API_KEY
    inspect = inspect_premium_promotion_status(stripe)
    return {
        "ok": inspect.get("resolved", False),
        "inspect": inspect,
    }


@app.get("/api/config/diagnostics")
async def get_config_diagnostics():
    """Endpoint de diagnóstico para verificar todas las configuraciones"""
    env_file_path = os.path.join(os.path.dirname(__file__), ".env")
    env_file_exists = os.path.exists(env_file_path)
    
    # Verificar variables directamente del sistema
    anthropic_from_system = os.getenv("ANTHROPIC_API_KEY", "")
    stripe_secret_from_system = os.getenv("STRIPE_API_KEY", "")
    stripe_public_from_system = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
    supabase_url = os.getenv("SUPABASE_URL", "").strip()
    supabase_service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    supabase_legacy_key = os.getenv("SUPABASE_KEY", "").strip()
    supabase_host = urlparse(supabase_url).hostname if supabase_url else None
    supabase_dns_resolves = False
    if supabase_host:
        try:
            socket.getaddrinfo(supabase_host, 443)
            supabase_dns_resolves = True
        except OSError:
            supabase_dns_resolves = False
    
    return {
        "environment": {
            "is_production": os.getenv("RAILWAY_ENVIRONMENT") is not None or os.getenv("RENDER") is not None,
            "env_file_exists": env_file_exists,
            "env_file_path": env_file_path if env_file_exists else None,
        },
        "anthropic": {
            "configured": bool(ANTHROPIC_API_KEY),
            "length": len(ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else 0,
            "in_system_env": bool(anthropic_from_system),
            "in_loaded_env": bool(ANTHROPIC_API_KEY),
            "client_initialized": anthropic_client is not None,
            "model": ANTHROPIC_MODEL,
        },
        "stripe": {
            "secret_configured": bool(STRIPE_API_KEY),
            "secret_in_system": bool(stripe_secret_from_system),
            "public_configured": bool(STRIPE_PUBLISHABLE_KEY),
            "public_in_system": bool(stripe_public_from_system),
            "webhook_configured": bool(STRIPE_WEBHOOK_SECRET),
            "sdk_available": stripe is not None,
        },
        "supabase": {
            "url_configured": bool(supabase_url),
            "service_role_key_configured": bool(supabase_service_role_key),
            "legacy_key_configured": bool(supabase_legacy_key),
            "effective_key_configured": bool(supabase_service_role_key or supabase_legacy_key),
            "url_host": supabase_host,
            "dns_resolves": supabase_dns_resolves,
        },
        "email": email_notifications.get_email_config_status(),
        "recommendations": []
    }


@app.get("/api/consultations")
async def get_consultations(x_veterinarian_id: str = Header(None), limit: int = 50):
    """Obtiene consultas del veterinario desde Supabase"""

    vet_id = _require_vet_id(x_veterinarian_id)

    rows, err = list_consultations(vet_id, limit=limit)
    if err:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err}")
    return {"consultations": [_serialize_consultation(r) for r in rows]}


@app.get("/api/consultations/{veterinarian_id}/history")
async def get_consultation_history(
    veterinarian_id: str,
    x_veterinarian_id: str = Header(None),
    limit: int = 50,
):
    """Historial de consultas del veterinario (Supabase)"""

    vet_id = _require_vet_id(x_veterinarian_id)
    if veterinarian_id.strip() != vet_id:
        raise HTTPException(status_code=403, detail="No autorizado para este historial")

    rows, err = list_consultations(vet_id, limit=limit)
    if err:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err}")
    return {"consultations": [_serialize_consultation(r) for r in rows]}


@app.put("/api/consultations/{consultation_id}/payload")
async def update_consultation_payload(
    consultation_id: str,
    payload: ConsultationPayloadUpdate,
    x_veterinarian_id: str = Header(None),
):
    """Actualiza payload (form_data/detalle_paciente) de una consulta (Supabase)."""
    vet_id = _require_vet_id(x_veterinarian_id)

    consultation = _require_consultation_owned(consultation_id, vet_id)

    current_payload = consultation.get("payload") or {}
    form_data = payload.form_data if payload.form_data is not None else current_payload.get("form_data")
    category = payload.category if payload.category is not None else current_payload.get("category")
    detalle = (
        payload.detalle_paciente
        if payload.detalle_paciente is not None
        else current_payload.get("detalle_paciente")
    )
    
    # Campos adicionales del paso 2 (observaciones clínicas)
    parametros_vitales = (
        payload.parametros_vitales
        if payload.parametros_vitales is not None
        else current_payload.get("parametros_vitales")
    )
    imagenes_videos = (
        payload.imagenes_videos
        if payload.imagenes_videos is not None
        else current_payload.get("imagenes_videos")
    )
    laboratorio_estudios = (
        payload.laboratorio_estudios
        if payload.laboratorio_estudios is not None
        else current_payload.get("laboratorio_estudios")
    )
    ambiente_manejo = (
        payload.ambiente_manejo
        if payload.ambiente_manejo is not None
        else current_payload.get("ambiente_manejo")
    )
    notas_adicionales = (
        payload.notas_adicionales
        if payload.notas_adicionales is not None
        else current_payload.get("notas_adicionales")
    )

    updated_payload = {
        "category": category,
        "form_data": form_data or {},
        "detalle_paciente": detalle,
        "parametros_vitales": parametros_vitales,
        "imagenes_videos": imagenes_videos,
        "laboratorio_estudios": laboratorio_estudios,
        "ambiente_manejo": ambiente_manejo,
        "notas_adicionales": notas_adicionales,
    }
    if current_payload.get("credit") is not None:
        updated_payload["credit"] = current_payload.get("credit")

    err_upd = update_consultation(
        consultation_id,
        {
            "payload": updated_payload,
            **(
                {"status": payload.status}
                if payload.status is not None
                else {}
            ),
        },
    )
    if err_upd:
        raise HTTPException(status_code=500, detail=f"Error actualizando consulta: {err_upd}")

    # Sync clinical chart from updated form_data
    patient_id = consultation.get("patient_id")
    org_id = consultation.get("organization_id")
    if patient_id and org_id and form_data:
        try:
            import clinic_db as _cdb
            from clinical_chart_sync import extract_chart_patch_from_form_data, extract_weight_kg

            chart_patch = extract_chart_patch_from_form_data(
                category,
                form_data,
                consultation_id=consultation_id,
            )
            # Avoid spawning duplicate open problems on every payload save
            chart_patch["problems"] = []
            weight = extract_weight_kg(form_data)
            _cdb.merge_patient_clinical_chart(
                patient_id,
                org_id,
                chart_patch,
                weight_kg=weight,
            )
        except Exception as sync_exc:  # noqa: BLE001
            print(f"[WARN] clinical_chart sync on payload: {sync_exc}")

    # Releer para regresar el estado más reciente
    fresh, err2 = get_consultation_by_id(consultation_id)
    if err2:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err2}")
    return _serialize_consultation(fresh or consultation)


@app.get("/api/consultation/{consultation_id}")
async def get_consultation(
    consultation_id: str,
    x_veterinarian_id: str = Header(None),
):
    """Obtiene una consulta específica (Supabase)"""

    vet_id = _require_vet_id(x_veterinarian_id)
    cons = _require_consultation_owned(consultation_id, vet_id)
    result = _serialize_consultation(cons)
    linked_studies, err_studies = list_medical_images_for_consultation(consultation_id)
    if err_studies:
        print(f"[WARN] linked_studies consultation={consultation_id}: {err_studies}")
    result["linked_studies"] = linked_studies or []
    return result


@app.put("/api/consultations/{consultation_id}/observations")
async def update_consultation_observations(
    consultation_id: str,
    observations: ObservationUpdate,
    x_veterinarian_id: str = Header(None),
):
    """Actualiza la consulta con las observaciones del paso 2"""

    vet_id = _require_vet_id(x_veterinarian_id)
    cons = _require_consultation_owned(consultation_id, vet_id)

    payload = cons.get("payload") or {}
    payload["detalle_paciente"] = observations.detalle_paciente
    # No enviar updated_at: la tabla consultations en prod no tiene esa columna (PGRST204).
    err_upd = update_consultation(
        consultation_id,
        {
            "payload": payload,
            "status": "in_progress",
        },
    )
    if err_upd:
        raise HTTPException(status_code=500, detail=f"Error actualizando: {err_upd}")

    return {"message": "Observaciones guardadas"}


@app.post("/api/consultations/{consultation_id}/analyze")
async def analyze_consultation(
    consultation_id: str,
    x_veterinarian_id: str = Header(None),
):
    """Genera síntesis clínica CDS L5 — solo disponible para Premium"""

    vet_id = _require_vet_id(x_veterinarian_id)
    consultation = _require_consultation_owned(consultation_id, vet_id)

    profile, err = get_profile(vet_id)
    if err or not profile:
        raise HTTPException(
            status_code=403,
            detail="No se pudo verificar tu membresía. La síntesis clínica CDS L5 solo está disponible para miembros Premium.",
        )

    import account_access as _account_access

    _account_access.require_veterinarian_account(profile)

    billing_profile = _with_team_membership(profile)
    user_email = profile.get("email", "")
    has_unlimited = has_unlimited_consultations(user_email) if user_email else False
    remaining = billing_profile.get("consultations_remaining", 0) or 0

    # Features (incl. grant temporal) — independiente del cupo CDS.
    require_feature_for_profile(
        billing_profile,
        "advanced_analysis",
        has_unlimited=has_unlimited,
    )
    
    payload = consultation.get("payload") or {}
    credit = payload.get("credit") if isinstance(payload.get("credit"), dict) else {}
    charge_on_success = (
        not has_unlimited
        and credit.get("policy") == CREDIT_POLICY_ON_ANALYSIS
        and not credit.get("charged_at")
    )

    # Consultas creadas antes de cobrar en /analyze ya descontaron al crearse
    # mientras siguen en draft/in_progress.
    consultation_status = (consultation.get("status") or "draft").lower()
    legacy_credit_already_used = (
        not credit.get("policy") and consultation_status in ("draft", "in_progress")
    )

    if charge_on_success and consultation_status == "analyzing":
        raise HTTPException(
            status_code=409,
            detail="Esta consulta ya está siendo analizada. Actualiza e intenta de nuevo.",
        )

    if (
        not has_unlimited
        and remaining <= 0
        and not legacy_credit_already_used
    ):
        raise HTTPException(
            status_code=403,
            detail="No tienes consultas disponibles. Por favor, suscríbete a un plan de membresía para continuar."
        )

    # Obtener datos de la consulta
    category = payload.get("category", "")
    form_data = payload.get("form_data", {})
    detalle_paciente = payload.get("detalle_paciente", "")
    
    # El system prompt se toma exclusivamente desde instrucciones_veterinarias.txt

    # Construir el mensaje con los datos del paciente
    patient_info = []
    for key, value in form_data.items():
        if value and value != "NO" and value != "":
            patient_info.append(f"- {key.replace('_', ' ').title()}: {value}")
    
    user_message = f"""Analiza el siguiente caso clínico:

**Especie**: {category.capitalize()}

**Datos del Paciente**:
{chr(10).join(patient_info)}

**Observaciones Clínicas del Veterinario**:
{detalle_paciente or 'No se proporcionaron observaciones adicionales.'}

Por favor, genera un análisis clínico completo."""

    analysis_claimed = False
    previous_status = consultation_status
    try:
        if charge_on_success:
            analysis_claimed, claim_err = claim_consultation_for_analysis(
                consultation_id,
                previous_status,
            )
            if claim_err:
                raise HTTPException(
                    status_code=500,
                    detail=f"Error reservando consulta para análisis: {claim_err}",
                )
            if not analysis_claimed:
                refreshed, _ = get_consultation_by_id(consultation_id)
                if refreshed and (refreshed.get("status") or "").lower() == "completed":
                    return {"analysis": _coerce_analysis_text(refreshed.get("analysis"))}
                raise HTTPException(
                    status_code=409,
                    detail="Esta consulta ya está siendo analizada. Actualiza e intenta de nuevo.",
                )

        analysis_text = await send_llm_message(
            [
                {
                    "type": "text",
                    "text": user_message,
                }
            ],
        )

        consultation_fields = {
            "analysis": analysis_text,
            "status": "completed",
        }
        debited_remaining = None
        bill_to_id = None
        if charge_on_success:
            bill_to_id = _consultation_bill_to_id(profile) or vet_id
            fresh_billing = _with_team_membership(get_profile(vet_id)[0] or profile)
            current_remaining = int(fresh_billing.get("consultations_remaining") or 0)
            debited_remaining, debit_err = _claim_analysis_credit(
                bill_to_id,
                current_remaining,
            )
            if debit_err:
                status_code = 500 if debit_err.startswith("Error descontando") else 409
                raise HTTPException(status_code=status_code, detail=debit_err)

            consultation_fields["payload"] = {
                **payload,
                "credit": {
                    **credit,
                    "charged_at": datetime.now(timezone.utc).isoformat(),
                },
            }

        err_upd = update_consultation(consultation_id, consultation_fields)
        if err_upd:
            if charge_on_success and bill_to_id and debited_remaining is not None:
                restored, restore_err = restore_consultation_credit(
                    bill_to_id,
                    debited_remaining,
                )
                if restore_err or not restored:
                    print(
                        "[ERROR] No se pudo revertir consultations_remaining "
                        f"profile={bill_to_id}: {restore_err or 'saldo cambió'}"
                    )
            raise HTTPException(status_code=500, detail=f"Error guardando análisis: {err_upd}")

        profile_after, _ = get_profile(vet_id)
        return {
            "analysis": analysis_text,
            "trial_survey_due": trial_survey.trial_survey_pending(
                _with_team_membership(profile_after or profile)
            ),
        }

    except ValueError as e:
        if analysis_claimed:
            update_consultation(consultation_id, {"status": previous_status})
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        if analysis_claimed:
            update_consultation(consultation_id, {"status": previous_status})
        raise HTTPException(status_code=502, detail=str(e))
    except HTTPException as e:
        if analysis_claimed:
            update_consultation(consultation_id, {"status": previous_status})
        raise
    except Exception as e:
        if analysis_claimed:
            update_consultation(consultation_id, {"status": previous_status})
        import traceback
        print(f"[ERROR] analyze_consultation: {str(e)}")
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Error generando análisis: {str(e)}")


def _column_missing_error(err: Optional[str], *columns: str) -> bool:
    text = (err or "").lower()
    if "does not exist" not in text and "42703" not in text:
        return False
    return any(col.lower() in text for col in columns)


@app.put("/api/consultations/{consultation_id}/rating")
async def set_consultation_rating(
    consultation_id: str,
    payload: ConsultationRatingUpdate,
    x_veterinarian_id: str = Header(None),
):
    """Guarda la calificación (1-5) de una consulta"""

    vet_id = _require_vet_id(x_veterinarian_id)
    _require_consultation_owned(consultation_id, vet_id)

    consultation, err = get_consultation_by_id(consultation_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err}")
    if not consultation:
        raise HTTPException(status_code=404, detail="Consulta no encontrada")

    rating_value = int(payload.rating)
    rated_at = datetime.now(timezone.utc).isoformat()
    err_upd = update_consultation(
        consultation_id,
        {
            "rating": rating_value,
            "rated_at": rated_at,
        },
    )
    if err_upd and "rated_at" in str(err_upd).lower() and not _column_missing_error(
        err_upd, "rating"
    ):
        err_upd = update_consultation(
            consultation_id,
            {"rating": rating_value},
        )
    # Schema antiguo sin columnas rating/rated_at: guardar en payload JSON.
    if err_upd and _column_missing_error(err_upd, "rating", "rated_at"):
        current_payload = dict(consultation.get("payload") or {})
        current_payload["rating"] = rating_value
        current_payload["rated_at"] = rated_at
        err_upd = update_consultation(
            consultation_id,
            {"payload": current_payload},
        )
        if not err_upd:
            print(
                "[WARN] consultations.rating ausente; calificación guardada en payload. "
                "Aplica supabase_migrations/20261026_consultation_rating.sql"
            )
    if err_upd:
        raise HTTPException(status_code=500, detail=f"Error guardando rating: {err_upd}")

    return {"consultation_id": consultation_id, "rating": rating_value}


@app.get("/api/consultations/stats")
async def get_consultation_stats(x_veterinarian_id: str = Header(None)):
    """Obtiene estadísticas de consultas"""

    vet_id = _require_vet_id(x_veterinarian_id)

    total, err = count_consultations_by_user(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err}")

    # Consultas del mes actual (approx)
    rows, err_rows = list_consultations(vet_id, limit=500)
    if err_rows:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err_rows}")
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    this_month = 0
    for c in rows:
        created_at = c.get("created_at")
        try:
            if created_at and datetime.fromisoformat(created_at) >= month_start:
                this_month += 1
        except Exception:
            continue

    return {"total": total, "this_month": this_month}


# ============================================
# MEMBERSHIP
# ============================================


@app.get("/api/membership/packages")
async def get_membership_packages():
    """Catálogo de membresías (editar en membership_catalog.py)"""
    return {
        "packages": MEMBERSHIP_PACKAGES,
        "featured_plan": FEATURED_PLAN_KEY,
        "info_items": MEMBERSHIP_INFO_ITEMS,
    }


@app.get("/api/consultations/credit-packages")
async def get_consultation_credit_packages():
    """Obtiene paquetes de recarga de consultas"""
    return {"packages": CONSULTATION_CREDIT_PACKAGES}


@app.post("/api/payments/checkout/session")
async def create_checkout_session(
    payment_request: PaymentRequest,
    request: Request,
    x_veterinarian_id: str = Header(None, alias="x-veterinarian-id"),
):
    """Crea sesión de pago (simulada) - Requiere autenticación"""

    vet_id = _require_vet_id(x_veterinarian_id)

    profile, err = get_profile(vet_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error verificando perfil: {err}")
    if not profile:
        raise HTTPException(
            status_code=404,
            detail="Usuario no encontrado. Por favor, regístrate primero."
        )

    import account_access as _account_access

    _account_access.require_veterinarian_account(profile)

    package_key = payment_request.package or payment_request.package_id
    if not package_key:
        raise HTTPException(status_code=400, detail="Paquete inválido")

    package = MEMBERSHIP_PACKAGES.get(package_key)
    if not package:
        raise HTTPException(status_code=404, detail="Paquete no encontrado")

    price = package[f"price_{payment_request.billing_cycle}"]
    session_id = f"sim_{uuid.uuid4()}"

    # Simular sesión de pago
    transaction_data = {
        "session_id": session_id,
        "type": "membership",
        "package": package_key,
        "billing_cycle": payment_request.billing_cycle,
        "amount": price,
        "currency": package["currency"],
        "status": "open",
        "payment_status": "unpaid",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "veterinarian_id": vet_id,
    }

    # Verificar si Stripe está disponible
    if not stripe:
        raise HTTPException(
            status_code=500,
            detail="Stripe SDK no está disponible. Por favor, contacta al administrador."
        )
    
    if not STRIPE_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="STRIPE_API_KEY no está configurada. Por favor, contacta al administrador."
        )
    
    stripe.api_key = STRIPE_API_KEY
    print(f"[DEBUG] Creando sesión Stripe para paquete: {package_key}, precio: {price}, ciclo: {payment_request.billing_cycle}")
    print(f"[DEBUG] Veterinarian ID: {x_veterinarian_id}")
    print(f"[DEBUG] Stripe API Key configurada: {STRIPE_API_KEY[:20]}...")
    
    try:
        success_url = (
            f"{payment_request.origin_url}/payment-success?session_id={{CHECKOUT_SESSION_ID}}"
        )
        cancel_url = f"{payment_request.origin_url}/membership"
        print(f"[DEBUG] Success URL: {success_url}")
        print(f"[DEBUG] Cancel URL: {cancel_url}")
        promo_kwargs = membership_promotion_checkout_kwargs(package_key, stripe)
        session = create_stripe_checkout_session(
            stripe,
            mode="payment",
            success_url=success_url,
            cancel_url=cancel_url,
            profile=profile,
            **promo_kwargs,
            line_items=[
                {
                    "price_data": {
                        "currency": package["currency"],
                        "product_data": {
                            "name": f"Membresía {package['name']}",
                            "metadata": {
                                "package_key": package_key,
                                "billing_cycle": payment_request.billing_cycle,
                            },
                        },
                        "unit_amount": int(round(price * 100)),
                    },
                    "quantity": 1,
                }
            ],
            metadata={
                "type": "membership",
                "package": package_key,
                "billing_cycle": payment_request.billing_cycle,
                "veterinarian_id": vet_id,
                "profesional_pais": profile.get("profesional_pais") or "MX",
                "consultations": str(package.get("consultations", 0)),
            },
        )

        session_id = session.id
        transaction_data["session_id"] = session_id
        transaction_data["stripe"] = True
        transaction, err = insert_payment_transaction(transaction_data)
        if err:
            raise HTTPException(status_code=500, detail=f"Error guardando transacción: {err}")

        asyncio.create_task(
            meta_capi.track_initiate_checkout_capi(
                session_id=session_id,
                package_id=package_key,
                value=price,
                currency=package["currency"],
                content_category="membership",
                veterinarian_id=vet_id,
                email=profile.get("email"),
                request=request,
            )
        )

        expected_subtotal_cents = int(round(price * 100))
        promo_requested = bool(promo_kwargs.get("discounts"))
        promo_applied = session_has_discount(session, expected_subtotal_cents)
        promo_resolution = None
        if promo_requested:
            _, promo_kind, promo_ref, _ = resolve_premium_promotion_discount(stripe)
            promo_resolution = {"kind": promo_kind, "id": promo_ref}

        return {
            "checkout_url": session.url,
            "session_id": session_id,
            "promo_requested": promo_requested,
            "promo_applied": promo_applied,
            "promo_resolution": promo_resolution,
            "amount_total": getattr(session, "amount_total", None),
            "amount_subtotal": getattr(session, "amount_subtotal", None),
            "amount_discount": (
                getattr(getattr(session, "total_details", None), "amount_discount", None)
            ),
            "promo_warning": (
                "El cupón no se aplicó en Stripe. Verifica restricciones del cupón o usa FRIENDS40."
                if promo_requested and not promo_applied
                else None
            ),
        }
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"[ERROR] Error creando sesión Stripe: {str(e)}")
        print(f"[ERROR] Traceback completo:\n{error_trace}")
        raise HTTPException(
            status_code=500,
            detail=f"Error creando sesión de pago: {str(e)}"
        )

    transaction, err = insert_payment_transaction(transaction_data)
    if err:
        raise HTTPException(status_code=500, detail=f"Error guardando transacción: {err}")

    checkout_url = f"{payment_request.origin_url}/payment-success?session_id={session_id}"

    return {
        "checkout_url": checkout_url,
        "session_id": session_id,
        "message": "Pago simulado - En producción, esto usaría Stripe",
    }


@app.post("/api/payments/stripe/webhook")
async def stripe_webhook(request: Request):
    """Webhook de Stripe para confirmar pagos"""

    if not stripe:
        raise HTTPException(status_code=500, detail="Stripe SDK no disponible")

    if not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=400, detail="STRIPE_WEBHOOK_SECRET no configurado")

    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")

    try:
        event = stripe.Webhook.construct_event(
            payload=payload, sig_header=sig_header, secret=STRIPE_WEBHOOK_SECRET
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Webhook inválido: {str(e)}")

    event_type = event.get("type")
    if event_type not in (
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    ):
        return {"received": True}

    session = event.get("data", {}).get("object", {}) or {}
    session_id = session.get("id")
    if not session_id:
        return {"received": True}

    payment_status = session.get("payment_status")
    status_value = session.get("status")
    metadata = session.get("metadata") or {}

    transaction, err = get_payment_transaction_by_session_id(session_id)
    if err:
        print(f"[ERROR] Error obteniendo transacción: {err}")
        return {"received": True}

    if not transaction:
        transaction_data = {
            "session_id": session_id,
            "type": metadata.get("type"),
            "package": metadata.get("package"),
            "package_id": metadata.get("package_id"),
            "billing_cycle": metadata.get("billing_cycle"),
            "credits": int(metadata.get("credits") or 0) if metadata.get("credits") else None,
            "currency": session.get("currency"),
            "amount": (session.get("amount_total") or 0) / 100 if session.get("amount_total") else None,
            "status": status_value,
            "payment_status": payment_status,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "veterinarian_id": metadata.get("veterinarian_id"),
            "stripe": True,
        }
        transaction, err = insert_payment_transaction(transaction_data)
        if err:
            print(f"[ERROR] Error insertando transacción: {err}")
            return {"received": True}
    else:
        err = sync_transaction_status(
            session_id,
            status=status_value,
            payment_status=payment_status,
        )
        if err:
            print(f"[ERROR] Error actualizando transacción: {err}")

    if payment_status != "paid":
        return {"received": True}

    _, fulfill_err, _ = fulfill_paid_transaction(transaction, metadata)
    if fulfill_err:
        print(f"[ERROR] Error activando beneficio del pago {session_id}: {fulfill_err}")

    refreshed_transaction, _ = get_payment_transaction_by_session_id(session_id)
    if refreshed_transaction:
        await _send_meta_purchase_if_needed(refreshed_transaction, session_id)

    return {"received": True}


@app.post("/api/payments/consultations/checkout/session")
async def create_consultations_checkout_session(
    payload: ConsultationCreditsPurchaseRequest,
    request: Request,
    x_veterinarian_id: str = Header(None),
):
    """Crea sesión de pago para recarga de consultas"""

    vet_id = _require_vet_id(x_veterinarian_id)
    if payload.veterinarian_id and payload.veterinarian_id.strip() != vet_id:
        raise HTTPException(status_code=403, detail="La identidad no coincide con la sesión")

    package = CONSULTATION_CREDIT_PACKAGES.get(payload.package_id)
    if not package:
        raise HTTPException(status_code=404, detail="Paquete no encontrado")

    veterinarian, err = get_profile(vet_id)
    if err or not veterinarian:
        raise HTTPException(status_code=404, detail="Veterinario no encontrado")

    import account_access as _account_access

    _account_access.require_veterinarian_account(veterinarian)

    quantity = int(payload.quantity or 1)
    credits = int(package["credits"]) * max(1, quantity)
    amount = float(package["price"]) * max(1, quantity)

    session_id = f"sim_{uuid.uuid4()}"
    transaction_data = {
        "session_id": session_id,
        "type": "consultation_credits",
        "package_id": payload.package_id,
        "credits": credits,
        "amount": amount,
        "currency": package["currency"],
        "status": "open",
        "payment_status": "unpaid",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "veterinarian_id": vet_id,
    }

    if stripe and STRIPE_API_KEY:
        stripe.api_key = STRIPE_API_KEY
        try:
            success_url = f"{payload.origin_url}/payment-success?session_id={{CHECKOUT_SESSION_ID}}"
            cancel_url = f"{payload.origin_url}/dashboard"
            session = create_stripe_checkout_session(
                stripe,
                mode="payment",
                success_url=success_url,
                cancel_url=cancel_url,
                profile=veterinarian,
                line_items=[
                    {
                        "price_data": {
                            "currency": package["currency"],
                            "product_data": {
                                "name": package["name"],
                            },
                            "unit_amount": int(round(float(package["price"]) * 100)),
                        },
                        "quantity": max(1, quantity),
                    }
                ],
                metadata={
                    "type": "consultation_credits",
                    "package_id": payload.package_id,
                    "credits": str(credits),
                    "veterinarian_id": vet_id,
                    "profesional_pais": veterinarian.get("profesional_pais") or "MX",
                },
            )

            session_id = session.id
            transaction_data["session_id"] = session_id
            transaction_data["stripe"] = True
            transaction, err = insert_payment_transaction(transaction_data)
            if err:
                raise HTTPException(status_code=500, detail=f"Error guardando transacción: {err}")

            asyncio.create_task(
                meta_capi.track_initiate_checkout_capi(
                    session_id=session_id,
                    package_id=payload.package_id,
                    value=amount,
                    currency=package["currency"],
                    content_category="consultation_credits",
                    veterinarian_id=vet_id,
                    email=veterinarian.get("email"),
                    request=request,
                )
            )

            return {"checkout_url": session.url, "session_id": session_id}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error creando sesión Stripe: {str(e)}")

    transaction, err = insert_payment_transaction(transaction_data)
    if err:
        raise HTTPException(status_code=500, detail=f"Error guardando transacción: {err}")
    checkout_url = f"{payload.origin_url}/payment-success?session_id={session_id}"
    return {
        "checkout_url": checkout_url,
        "session_id": session_id,
        "message": "Pago simulado - En producción, esto usaría Stripe",
    }


@app.get("/api/payments/checkout/status/{session_id}")
async def get_checkout_status(session_id: str, x_veterinarian_id: str = Header(None)):
    """Obtiene estado del pago del usuario autenticado."""

    vet_id = _require_vet_id(x_veterinarian_id)

    transaction, err = get_payment_transaction_by_session_id(session_id)
    if err:
        raise HTTPException(status_code=500, detail=f"Error obteniendo transacción: {err}")

    if not transaction:
        raise HTTPException(status_code=404, detail="Transacción no encontrada")

    _require_payment_session_owned(transaction, vet_id)

    status_value = transaction.get("status", "open")
    payment_status = transaction.get("payment_status", "unpaid")

    if stripe and STRIPE_API_KEY and str(session_id).startswith("cs_"):
        stripe.api_key = STRIPE_API_KEY
        try:
            session = stripe.checkout.Session.retrieve(session_id)
            status_value = session.status
            payment_status = session.payment_status
            err_upd = sync_transaction_status(
                session_id,
                status=status_value,
                payment_status=payment_status,
            )
            if err_upd:
                print(f"[ERROR] Error actualizando transacción: {err_upd}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error verificando Stripe: {str(e)}")
    else:
        status_value = "complete"
        payment_status = "paid"
        err_upd = sync_transaction_status(
            session_id,
            status=status_value,
            payment_status=payment_status,
        )
        if err_upd:
            print(f"[ERROR] Error actualizando transacción: {err_upd}")

    updated_veterinarian = None

    if payment_status == "paid":
        updated_veterinarian, fulfill_err, _ = fulfill_paid_transaction(transaction)
        if fulfill_err:
            print(f"[ERROR] Error activando beneficio del pago {session_id}: {fulfill_err}")
        if updated_veterinarian is None:
            veterinarian_id = transaction.get("veterinarian_id") or vet_id
            if veterinarian_id:
                updated_veterinarian, _ = get_profile(veterinarian_id)

        refreshed_transaction, _ = get_payment_transaction_by_session_id(session_id)
        if refreshed_transaction:
            await _send_meta_purchase_if_needed(refreshed_transaction, session_id)

    return {
        "status": status_value,
        "payment_status": payment_status,
        "session_id": session_id,
        "purchase_type": transaction.get("type"),
        "package": transaction.get("package"),
        "amount": transaction.get("amount"),
        "credits": transaction.get("credits"),
        "veterinarian": updated_veterinarian,
        "activation_pending": is_async_payment_pending(payment_status, status_value),
        "currency": transaction.get("currency") or "mxn",
    }


# ============================================
# MEDICAL IMAGES (Simplified)
# ============================================


class ImageInterpretRequest(BaseModel):
    veterinarian_id: str
    image_base64: Optional[str] = Field(default=None)
    image_type: str = "blood_test"
    patient_name: Optional[str] = Field(default=None)
    patient_id: Optional[str] = Field(default=None)
    consultation_id: Optional[str] = Field(default=None)
    additional_context: Optional[str] = Field(default=None)
    pasted_study_data: Optional[str] = Field(default=None)


def _strip_data_url_base64(value: str) -> str:
    value = (value or "").strip()
    if "," in value:
        return value.split(",", 1)[1]
    return value


def _resolve_medical_image_patient(
    vet_id: str,
    *,
    patient_id: Optional[str] = None,
    patient_name: Optional[str] = None,
    consultation_id: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Valida y resuelve patient_id + patient_name para medical_images.
    Prioridad: patient_id explícito → consulta ligada → coincidencia exacta por nombre en la org.
    """
    import clinic_db as _clinic_db

    resolved_id: Optional[str] = (patient_id or "").strip() or None
    resolved_name: Optional[str] = (patient_name or "").strip() or None

    org_ctx, org_err = _clinic_db.ensure_organization_for_profile(vet_id)
    if org_err or not org_ctx:
        return (resolved_id, resolved_name)

    org = org_ctx.get("organization") or {}
    membership = org_ctx.get("membership") or {}
    org_id = org.get("id") or membership.get("organization_id")
    if not org_id:
        return (resolved_id, resolved_name)

    if resolved_id:
        try:
            uuid.UUID(resolved_id)
        except (ValueError, AttributeError):
            print(f"[WARN] patient_id inválido en lab: {resolved_id}")
            resolved_id = None
        else:
            patient, p_err = _clinic_db.get_patient(resolved_id, org_id)
            if p_err or not patient:
                print(f"[WARN] patient_id no encontrado en organización: {resolved_id}")
                resolved_id = None
            else:
                resolved_name = (patient.get("name") or resolved_name or "").strip() or None
                return (resolved_id, resolved_name)

    if consultation_id:
        try:
            uuid.UUID(consultation_id)
            cons, cons_err = get_consultation_by_id(consultation_id)
            if not cons_err and cons:
                cons_patient_id = (cons.get("patient_id") or "").strip() or None
                if cons_patient_id:
                    patient, _ = _clinic_db.get_patient(cons_patient_id, org_id)
                    if patient:
                        return (
                            cons_patient_id,
                            (patient.get("name") or resolved_name or "").strip() or None,
                        )
                payload = cons.get("payload") or {}
                form_data = payload.get("form_data") or {}
                payload_name = (
                    form_data.get("nombre_mascota")
                    or form_data.get("nombre")
                    or payload.get("nombre_mascota")
                )
                if payload_name and not resolved_name:
                    resolved_name = str(payload_name).strip()
        except (ValueError, AttributeError):
            pass

    if resolved_name and not resolved_id:
        matches, _ = _clinic_db.list_patients(org_id, search=resolved_name, limit=20)
        exact = [
            p
            for p in (matches or [])
            if (p.get("name") or "").strip().lower() == resolved_name.strip().lower()
        ]
        if len(exact) == 1:
            return (exact[0]["id"], exact[0].get("name") or resolved_name)

    return (resolved_id, resolved_name)


def _lab_analysis_prompt(
    _image_type: str,
    patient_name: Optional[str],
    additional_context: Optional[str],
    pasted: Optional[str],
    *,
    from_markitdown: bool = False,
    has_image_attachment: bool = False,
) -> str:
    """
    Mensaje de usuario para laboratorio: solo datos del caso y del estudio.
    El formato de respuesta lo define exclusivamente instrucciones_veterinarias.txt.
    """
    parts: List[str] = []
    if patient_name:
        parts.append(f"Paciente: {patient_name}")
    if additional_context and str(additional_context).strip():
        parts.append(f"Observaciones del veterinario: {additional_context.strip()}")
    if pasted and str(pasted).strip():
        section_title = (
            "Resultados del estudio (extraídos del PDF)"
            if from_markitdown
            else "Resultados del estudio"
        )
        parts.append(f"{section_title}:\n{pasted.strip()}")
    elif has_image_attachment:
        parts.append(
            "Resultados del estudio: ver imágenes adjuntas en este mensaje."
        )
    return "\n\n".join(parts)


def _build_lab_vision_content_blocks(
    image_base64: str,
    image_type: str,
    prompt_text: str,
) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = [{"type": "text", "text": prompt_text}]
    raw = _strip_data_url_base64(image_base64)
    is_pdf = image_type == "pdf_report" or raw.startswith("JVBERi")

    if is_pdf:
        try:
            import fitz
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="El servidor no puede leer PDFs de laboratorio (falta PyMuPDF).",
            ) from exc
        pdf_bytes = base64.b64decode(raw)
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        total = len(doc)
        max_pages = min(total, 5)
        if total > max_pages:
            blocks[0]["text"] = (
                f"NOTA: El PDF tiene {total} páginas; se analizan las primeras {max_pages}.\n\n"
                + blocks[0]["text"]
            )
        for page_num in range(max_pages):
            page = doc[page_num]
            pix = page.get_pixmap(matrix=fitz.Matrix(150 / 72, 150 / 72))
            img_b64 = base64.b64encode(pix.tobytes("png")).decode("utf-8")
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": img_b64,
                    },
                }
            )
        doc.close()
    else:
        media_type = "image/jpeg"
        if raw.startswith("iVBOR"):
            media_type = "image/png"
        elif raw.startswith("R0lGOD"):
            media_type = "image/gif"
        elif raw.startswith("UklGR"):
            media_type = "image/webp"
        blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": raw,
                },
            }
        )
    return blocks


@app.post("/api/medical-images/interpret")
async def interpret_medical_image(
    request: ImageInterpretRequest,
    x_veterinarian_id: str = Header(None),
):
    """Interpreta estudios de laboratorio (PDF, imagen o texto) — Premium."""

    vet_id = _require_vet_id(x_veterinarian_id)
    if request.veterinarian_id and request.veterinarian_id.strip() != vet_id:
        raise HTTPException(status_code=403, detail="La identidad no coincide con la sesión")

    vet_profile, err_profile = get_profile(vet_id)
    if err_profile:
        raise HTTPException(status_code=500, detail=f"Error perfil: {err_profile}")
    if not vet_profile:
        if vet_id.startswith("dev-"):
            seed_profile = {
                "id": vet_id,
                "email": f"{vet_id}@example.com",
                "nombre": "Dev Veterinario",
                "membership_type": "premium",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            _, err_up = upsert_profile(seed_profile)
            if err_up:
                raise HTTPException(status_code=500, detail=f"Error creando perfil: {err_up}")
            vet_profile = seed_profile
        else:
            raise HTTPException(status_code=404, detail="Veterinario no encontrado")

    user_email = vet_profile.get("email", "")
    has_unlimited = has_unlimited_consultations(user_email) if user_email else False
    require_feature_for_profile(vet_profile, "medical_images", has_unlimited=has_unlimited)

    has_file = bool(request.image_base64 and str(request.image_base64).strip())
    has_text = bool(request.pasted_study_data and str(request.pasted_study_data).strip())
    if not has_file and not has_text:
        raise HTTPException(
            status_code=400,
            detail="Sube un PDF/imagen del laboratorio o pega los resultados del estudio.",
        )

    image_id = str(uuid.uuid4())
    stored_image_type = request.image_type
    extraction_method = "text" if has_text and not has_file else "image"
    pdf_markdown: Optional[str] = None

    if has_file:
        raw = _strip_data_url_base64(request.image_base64)
        if raw.startswith("JVBERi"):
            stored_image_type = "pdf_report"

    if has_file and stored_image_type == "pdf_report":
        try:
            pdf_bytes = base64.b64decode(_strip_data_url_base64(request.image_base64))
            pdf_markdown, md_error = convert_pdf_bytes_to_markdown(pdf_bytes)
            if pdf_markdown:
                extraction_method = "markitdown"
                print(
                    f"[LAB] MarkItDown extrajo {len(pdf_markdown)} caracteres del PDF "
                    f"(motor MarkItDown-MCP / convert_to_markdown)"
                )
            elif md_error:
                print(f"[LAB] MarkItDown no aplicable: {md_error}")
        except Exception as exc:
            print(f"[LAB] Error decodificando PDF para MarkItDown: {exc}")
            pdf_markdown = None

    uses_vision = has_file and not pdf_markdown

    # Validar consultation_id (UUID) antes de resolver paciente
    valid_consultation_id = None
    if request.consultation_id:
        try:
            uuid.UUID(request.consultation_id)
            valid_consultation_id = request.consultation_id
        except (ValueError, AttributeError):
            print(
                f"[WARN] consultation_id inválido (no es UUID): {request.consultation_id}. "
                "No se ligará la imagen a la consulta."
            )

    resolved_patient_id, resolved_patient_name = _resolve_medical_image_patient(
        vet_id,
        patient_id=request.patient_id,
        patient_name=request.patient_name,
        consultation_id=valid_consultation_id,
    )
    if resolved_patient_id:
        print(f"[LAB] Paciente vinculado: {resolved_patient_id} ({resolved_patient_name or 'sin nombre'})")
    elif resolved_patient_name:
        print(f"[LAB] Estudio sin patient_id; solo nombre libre: {resolved_patient_name}")

    prompt_text = _lab_analysis_prompt(
        stored_image_type,
        resolved_patient_name,
        request.additional_context,
        pdf_markdown if pdf_markdown else (request.pasted_study_data if has_text else None),
        from_markitdown=bool(pdf_markdown),
        has_image_attachment=uses_vision,
    )

    try:
        if uses_vision:
            content_blocks = _build_lab_vision_content_blocks(
                request.image_base64,
                stored_image_type,
                prompt_text,
            )
            if stored_image_type == "pdf_report":
                extraction_method = "vision"
        else:
            content_blocks = [{"type": "text", "text": prompt_text}]
            if has_text and not has_file:
                extraction_method = "text"
            elif pdf_markdown:
                extraction_method = "markitdown"

        instructions_text = _load_system_instructions() or ""
        print(
            f"[LAB] System prompt: {os.path.basename(ANTHROPIC_INSTRUCTIONS_FILE)} "
            f"({len(instructions_text)} caracteres), método={extraction_method}"
        )
        analysis_text = await send_llm_message(
            content_blocks,
            compress_user=False,
        )

        print(f"[DEBUG] ✅ Respuesta recibida de Claude: {len(analysis_text)} caracteres")
        print(f"[DEBUG] Primeros 300 caracteres de la respuesta:")
        print(f"[DEBUG] {analysis_text[:300]}...")

        findings: List[str] = []
        recommendations: List[str] = []

    except ValueError as e:
        print(f"[ERROR] ValueError: {str(e)}")
        analysis_text = f"Error: {str(e)}"
        findings = []
        recommendations = []
    except RuntimeError as e:
        print(f"[ERROR] RuntimeError: {str(e)}")
        analysis_text = f"Error al analizar imagen: {str(e)}"
        findings = []
        recommendations = []
    except Exception as e:
        import traceback
        print(f"[ERROR] Exception: {str(e)}")
        print(f"[ERROR] Traceback: {traceback.format_exc()}")
        analysis_text = f"Error al analizar imagen: {str(e)}"
        findings = []
        recommendations = []

    # No se suben imágenes - solo se analizan datos de texto pegados
    public_url = None

    created_at = datetime.now(timezone.utc).isoformat()

    analysis_row = {
        "id": image_id,
        "user_id": vet_id,
        "consultation_id": valid_consultation_id,
        "image_type": stored_image_type,
        "patient_name": resolved_patient_name,
        "patient_id": resolved_patient_id,
        "image_url": public_url,
        "analysis": analysis_text,
        "findings": findings,
        "recommendations": recommendations,
        "created_at": created_at,
        "extraction_method": extraction_method,
    }
    if request.additional_context and str(request.additional_context).strip():
        analysis_row["additional_context"] = str(request.additional_context).strip()

    inserted, err_ins = insert_medical_image(analysis_row)
    if err_ins:
        print(f"[ERROR] Error guardando análisis en medical_images: {err_ins}")
        print(f"[ERROR] Datos que se intentaron guardar: {analysis_row}")
        raise HTTPException(status_code=500, detail=f"Error guardando imagen: {err_ins}")
    else:
        print(f"[DEBUG] ✅ Análisis guardado correctamente en medical_images con ID: {image_id}")
        print(
            f"[DEBUG] user_id: {vet_id}, patient_id: {resolved_patient_id}, "
            f"image_type: {stored_image_type}"
        )
        saved = inserted or {}
        if resolved_patient_id and not saved.get("patient_id"):
            print(
                "[WARN] El análisis se guardó sin patient_id en BD. "
                "Verifica la migración 20260615_medical_images_patient_id.sql en Supabase."
            )

    # Ligar interpretación con la consulta (si se proporcionó un UUID válido)
    if valid_consultation_id:
        cons, err_cons = get_consultation_by_id(valid_consultation_id)
        if err_cons:
            print(f"[WARN] No se pudo obtener consulta para ligar imagen: {err_cons}")
        elif cons:
            payload = cons.get("payload") or {}
            linked_images = payload.get("medical_images", [])
            linked_images.append(
                {
                    "image_id": image_id,
                    "image_type": stored_image_type,
                    "patient_name": resolved_patient_name,
                    "created_at": created_at,
                    "image_url": public_url,
                }
            )
            payload["medical_images"] = linked_images
            err_upd = update_consultation(valid_consultation_id, {"payload": payload})
            if err_upd:
                print(f"[WARN] No se pudo ligar imagen a consulta: {err_upd}")

    response_payload = jsonable_encoder(inserted or analysis_row)
    if isinstance(response_payload, dict):
        instructions_text = _load_system_instructions() or ""
        response_payload["prompt_source"] = os.path.basename(
            ANTHROPIC_INSTRUCTIONS_FILE or "instrucciones_veterinarias.txt"
        )
        response_payload["instructions_chars"] = len(instructions_text)
    return response_payload


@app.get("/api/medical-images/history")
async def get_image_history(x_veterinarian_id: str = Header(None), limit: int = 20):
    """Historial de interpretaciones de laboratorio — Premium."""

    vet_id = _require_vet_id(x_veterinarian_id)

    vet_profile, err_profile = get_profile(vet_id)
    if err_profile:
        raise HTTPException(status_code=500, detail=f"Error perfil: {err_profile}")
    if not vet_profile:
        raise HTTPException(status_code=404, detail="Veterinario no encontrado")

    user_email = vet_profile.get("email", "")
    has_unlimited = has_unlimited_consultations(user_email) if user_email else False
    require_feature_for_profile(vet_profile, "medical_images", has_unlimited=has_unlimited)

    rows, err = list_medical_images(vet_id, limit=limit)
    if err:
        raise HTTPException(status_code=500, detail=f"Error consultando: {err}")
    return {"images": rows}


# Admin GUIAA: usar rutas protegidas en clinic_routes (/api/admin/*)

# ============================================
# RUN SERVER
# ============================================

if __name__ == "__main__":
    import uvicorn

    try:
        from supabase_client import ensure_storage_bucket_public

        bucket_err = ensure_storage_bucket_public("uploads")
        if bucket_err:
            print(f"[WARN] Bucket uploads: {bucket_err}")
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] No se pudo verificar bucket uploads: {exc}")

    print("Iniciando Savant Vet API - Modo Local")
    print("Base de datos: Supabase")
    print("Servidor local: http://127.0.0.1:8000")
    print("Red local (LAN): http://0.0.0.0:8000")
    print("Docs: http://127.0.0.1:8000/docs")
    # 0.0.0.0 permite acceso desde IP de red (ej. 192.168.x.x:3000 → :8000)
    uvicorn.run(app, host="0.0.0.0", port=8000)
