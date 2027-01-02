from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel
from typing import Optional
import secrets
from app.core.security import get_current_user
from app.core.database import get_global_db
from app.models.user import User
from app.services.ai_analyzer import test_api_key, _get_dynamic_hierarchy, list_available_models

router = APIRouter()

class UserSettingsUpdate(BaseModel):
    gemini_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    preferred_model: Optional[str] = None
    tts_voice: Optional[str] = None
    tts_speed: Optional[str] = None

class TestAPIRequest(BaseModel):
    provider: str
    model: Optional[str] = None
    api_key: Optional[str] = None

@router.get("/profile")
async def get_profile(
    background_tasks: BackgroundTasks, 
    current_user: User = Depends(get_current_user)
):
    # Al entrar en la app (se llama a /profile), disparamos un refresco de modelos en 2º plano
    # Solo si tiene alguna API Key configurada
    keys = {
        "gemini": current_user.gemini_api_key,
        "openai": current_user.openai_api_key,
        "groq": getattr(current_user, "groq_api_key", None),
        "preferred_model": current_user.preferred_model
    }
    if any([keys["gemini"], keys["openai"], keys["groq"]]):
        # No bloqueamos el login, lo hacemos en background
        # Quitamos force=True para usar caché si existe y no saturar la API
        background_tasks.add_task(_get_dynamic_hierarchy, keys, force=False)

    return {
        "id": current_user.id,
        "email": current_user.email,
        "username": current_user.username,
        "totp_enabled": current_user.totp_enabled,
        "email_otp_enabled": current_user.email_otp_enabled,
        "avatar_color": current_user.avatar_color,
        "created_at": current_user.created_at,
        "preferred_model": current_user.preferred_model,
        # No devolvemos las claves completas por seguridad
        "has_gemini": bool(current_user.gemini_api_key),
        "has_openai": bool(current_user.openai_api_key),
        "has_groq": bool(getattr(current_user, 'groq_api_key', None)),
        "tts_voice": getattr(current_user, 'tts_voice', 'alloy') or 'alloy',
        "tts_speed": getattr(current_user, 'tts_speed', '1.0') or '1.0',
    }

async def _new_shortcut_token(user: User, db: AsyncSession) -> str:
    user.shortcut_token = secrets.token_urlsafe(24)
    await db.merge(user)
    await db.commit()
    return user.shortcut_token

@router.get("/shortcut-token")
async def get_shortcut_token(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_global_db)
):
    return {"token": current_user.shortcut_token or await _new_shortcut_token(current_user, db)}

@router.post("/shortcut-token")
async def reset_shortcut_token(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_global_db)
):
    return {"token": await _new_shortcut_token(current_user, db)}

@router.get("/settings")
async def get_settings(current_user: User = Depends(get_current_user)):
    def mask(k): return f"{k[:4]}...{k[-4:]}" if k and len(k) > 10 else None
    return {
        "gemini_api_key": mask(current_user.gemini_api_key),
        "openai_api_key": mask(current_user.openai_api_key),
        "groq_api_key": mask(getattr(current_user, 'groq_api_key', None)),
        "preferred_model": current_user.preferred_model,
        "has_gemini": bool(current_user.gemini_api_key),
        "has_openai": bool(current_user.openai_api_key),
        "has_groq": bool(getattr(current_user, 'groq_api_key', None)),
        "tts_voice": getattr(current_user, 'tts_voice', 'alloy') or 'alloy',
        "tts_speed": getattr(current_user, 'tts_speed', '1.0') or '1.0',
    }

@router.put("/settings")
async def update_settings(
    settings_data: UserSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_global_db)
):
    if settings_data.gemini_api_key is not None:
        current_user.gemini_api_key = settings_data.gemini_api_key
    if settings_data.openai_api_key is not None:
        current_user.openai_api_key = settings_data.openai_api_key
    if settings_data.groq_api_key is not None:
        # Guardamos de forma segura incluso si la columna aún no existe en la DB (graceful)
        try:
            current_user.groq_api_key = settings_data.groq_api_key
        except Exception:
            pass
    if settings_data.preferred_model is not None:
        current_user.preferred_model = settings_data.preferred_model
    if settings_data.tts_voice is not None:
        current_user.tts_voice = settings_data.tts_voice
    if settings_data.tts_speed is not None:
        current_user.tts_speed = settings_data.tts_speed
    
    await db.merge(current_user)
    await db.commit()
    return {"status": "success"}

@router.get("/ai-models")
async def get_ai_models(current_user: User = Depends(get_current_user)):
    """Modelos reales de los proveedores cuya clave ha guardado el usuario (para elegir el predeterminado)."""
    keys = {
        "gemini": current_user.gemini_api_key,
        "openai": current_user.openai_api_key,
        "groq": getattr(current_user, "groq_api_key", None),
    }
    if not any(keys.values()):
        return {"models": []}
    try:
        return {"models": await list_available_models(keys)}
    except Exception as e:
        print(f"[API] No se pudo listar los modelos: {e}")
        return {"models": []}

@router.post("/test-api")
async def test_api_endpoint(
    data: TestAPIRequest,
    current_user: User = Depends(get_current_user)
):
    key_to_test = data.api_key
    
    # Si no nos pasan la llave (enmascarada), usamos la de DB
    if not key_to_test or "..." in key_to_test:
        if data.provider == "gemini":
            key_to_test = current_user.gemini_api_key
        elif data.provider == "openai":
            key_to_test = current_user.openai_api_key
        elif data.provider == "groq":
            key_to_test = getattr(current_user, 'groq_api_key', None)
    
    if not key_to_test:
        raise HTTPException(status_code=400, detail="No hay clave de API para probar")

    # Si no se especifica modelo, usamos el descubrimiento dinámico
    model = data.model
    if not model:
        # Intentamos descubrir el mejor modelo disponible
        keys = {"gemini": "", "openai": "", "groq": ""}
        keys[data.provider] = key_to_test
        hierarchy = await _get_dynamic_hierarchy(keys, force=True)
        
        if hierarchy:
            # El primero de la lista es el de mayor score
            model = hierarchy[0][1]
        else:
            # Fallback seguro por si falla el descubrimiento
            if data.provider == "gemini": model = "gemini-2.5-flash"
            elif data.provider == "groq": model = "llama-3.3-70b-versatile"
            elif data.provider == "openai": model = "gpt-4o-mini"
    
    try:
        success = await test_api_key(data.provider, key_to_test, model)
        if success:
            return {"status": "success", "message": f"Conexión con {data.provider.title()} establecida correctamente ✓"}
        else:
            return {"status": "error", "message": "Respuesta inesperada de la IA"}
    except Exception as e:
        error_msg = str(e)
        if "API key not found" in error_msg or "invalid_api_key" in error_msg: 
            error_msg = "Clave de API no válida o revocada"
        if "quota" in error_msg.lower(): 
            error_msg = "Has excedido tu cuota de API"
        raise HTTPException(status_code=400, detail=error_msg)


# ── Avisos propios (campana de la app y webhook opcional) ────────────────────
class NotifPrefsUpdate(BaseModel):
    eventos: dict = {}
    webhook_url: str = ""
    telegram_chat_id: str = ""
    telegram_token: Optional[str] = None   # None = dejar el guardado; "" = quitarlo


@router.get("/notifications")
async def listar_avisos(current_user: User = Depends(get_current_user)):
    from sqlalchemy import select, desc
    from app.core.database import get_user_db
    from app.models.book import Notification
    async for db in get_user_db(current_user.id):
        filas = (await db.execute(select(Notification).order_by(desc(Notification.created_at)).limit(40))).scalars().all()
        return {
            "no_leidas": sum(1 for n in filas if not n.leida),
            "avisos": [{"id": n.id, "evento": n.evento, "titulo": n.titulo, "cuerpo": n.cuerpo or "", "book_id": n.book_id,
                        "leida": bool(n.leida), "fecha": n.created_at.isoformat() if n.created_at else None} for n in filas],
        }


@router.post("/notifications/read")
async def marcar_avisos_leidos(current_user: User = Depends(get_current_user)):
    from sqlalchemy import update
    from app.core.database import get_user_db
    from app.models.book import Notification
    async for db in get_user_db(current_user.id):
        await db.execute(update(Notification).where(Notification.leida == False).values(leida=True))  # noqa: E712
        await db.commit()
        return {"ok": True}


@router.get("/notifications/prefs")
async def leer_prefs_avisos(current_user: User = Depends(get_current_user)):
    from app.services.notificar import leer_prefs, EVENTOS
    return {**leer_prefs(getattr(current_user, "notif_prefs", None)), "catalogo": EVENTOS, "telegram_token_guardado": bool(getattr(current_user, "telegram_token", None))}


@router.put("/notifications/prefs")
async def guardar_prefs_avisos(
    req: NotifPrefsUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_global_db),
):
    import json
    import re
    from app.services.notificar import leer_prefs, url_webhook_valida, EVENTOS
    url = (req.webhook_url or "").strip()
    if url and not url_webhook_valida(url):
        raise HTTPException(400, "El webhook debe ser una dirección http(s) pública (no se admiten direcciones de la red local).")
    chat = (req.telegram_chat_id or "").strip()
    if chat and not re.fullmatch(r"-?\d{3,20}", chat):
        raise HTTPException(400, "El chat_id de Telegram es un número (puede empezar por -).")
    token = (req.telegram_token or "").strip() if req.telegram_token is not None else None
    if token and not re.fullmatch(r"\d{6,12}:[A-Za-z0-9_-]{30,60}", token):
        raise HTTPException(400, "El token del bot no tiene el formato esperado (123456789:AAH…).")
    prefs = leer_prefs(json.dumps({"eventos": req.eventos, "webhook_url": url, "telegram_chat_id": chat}))
    user = (await db.execute(select(User).where(User.id == current_user.id))).scalar_one()
    user.notif_prefs = json.dumps(prefs)
    if token is not None:
        user.telegram_token = token or None
    await db.commit()
    return {**prefs, "catalogo": EVENTOS, "telegram_token_guardado": bool(user.telegram_token)}


@router.post("/notifications/test")
async def probar_aviso(current_user: User = Depends(get_current_user)):
    from app.services.notificar import notificar
    await notificar(current_user.id, "prueba", "Aviso de prueba", "Si ves esto, los avisos de BookTracker funcionan.", forzar=True)
    return {"ok": True}
