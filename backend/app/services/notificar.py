"""
Avisos propios de la app: campana dentro de BookTracker y, si el usuario lo configura, un webhook genérico (POST JSON).
No depende de ningún bot ni servicio externo. El usuario elige en Mi Perfil qué eventos avisan y por qué canal.
"""
import asyncio
import ipaddress
import json
import socket
import threading
from urllib.parse import urlparse

import httpx
from sqlalchemy import select

EVENTOS = {
    "libro_completo": "Un libro termina su análisis",
    "libro_error": "Un libro falla o queda incompleto",
    "cola_vacia": "La cola de análisis se vacía",
    "trabajo_terminado": "Un trabajo de Ajustes → Trabajos termina (autores, carátulas…)",
    "cuota_agotada": "La IA se queda sin cuota y los trabajos esperan",
    "cuota_restablecida": "La cuota de IA vuelve y se retoma el trabajo",
}
# Los eventos que el usuario aún no ha configurado avisan en la campana y, si tiene bot, también en Telegram
_DEF = {"app": True, "webhook": False, "telegram": True}
PREFS_DEFECTO = {"eventos": {e: dict(_DEF) for e in EVENTOS}, "webhook_url": "", "telegram_chat_id": ""}


def leer_prefs(raw) -> dict:
    prefs = json.loads(json.dumps(PREFS_DEFECTO))
    try:
        data = json.loads(raw) if raw else {}
    except Exception:
        data = {}
    for e in EVENTOS:
        d = (data.get("eventos") or {}).get(e) or {}
        prefs["eventos"][e] = {"app": bool(d.get("app", _DEF["app"])), "webhook": bool(d.get("webhook", _DEF["webhook"])), "telegram": bool(d.get("telegram", _DEF["telegram"]))}
    prefs["webhook_url"] = str(data.get("webhook_url") or "").strip()
    prefs["telegram_chat_id"] = str(data.get("telegram_chat_id") or "").strip()
    return prefs


def url_webhook_valida(url: str) -> bool:
    """Solo http(s) hacia direcciones públicas: el servidor no debe poder atacar la red de la casa (SSRF)."""
    try:
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            return False
        for info in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80)):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
                return False
        return True
    except Exception:
        return False


async def notificar(user_id: str, evento: str, titulo: str, cuerpo: str = "", book_id: str = None, forzar: bool = False) -> None:
    """Guarda el aviso en la app y/o lo manda al webhook, según las preferencias del usuario. Nunca lanza."""
    try:
        from app.core.database import _global_session_factory, get_user_db
        from app.models.book import Notification
        from app.models.user import User
        async with _global_session_factory() as gdb:
            user = (await gdb.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not user:
            return
        prefs = leer_prefs(getattr(user, "notif_prefs", None))
        p = prefs["eventos"].get(evento, dict(_DEF))
        if p["app"] or forzar:
            async for db in get_user_db(user_id):
                db.add(Notification(evento=evento, titulo=titulo[:200], cuerpo=cuerpo[:1000], book_id=book_id))
                await db.commit()
                break
        url = prefs["webhook_url"]
        if url and (p["webhook"] or forzar) and url_webhook_valida(url):
            async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
                await c.post(url, json={"app": "BookTracker", "evento": evento, "titulo": titulo, "mensaje": cuerpo, "book_id": book_id})
        token, chat = getattr(user, "telegram_token", None), prefs["telegram_chat_id"]
        if token and chat and (p["telegram"] or forzar):
            import html
            texto = f"📚 <b>BookTracker</b>\n{html.escape(titulo)}" + (f"\n{html.escape(cuerpo)}" if cuerpo else "")
            async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
                r = await c.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat, "text": texto[:4000], "parse_mode": "HTML"})
                if r.status_code != 200:
                    print(f"[NOTIF] Telegram respondió {r.status_code}: {r.text[:120]}")   # sin token en el log
    except Exception as e:
        print(f"[NOTIF] {evento}: {type(e).__name__}")   # no se imprime el mensaje: una URL de Telegram lleva el token


def notificar_fondo(user_id: str, evento: str, titulo: str, cuerpo: str = "", book_id: str = None) -> None:
    """Versión para código síncrono (cola, workers): lo envía en un hilo aparte sin bloquear."""
    threading.Thread(target=lambda: asyncio.run(notificar(user_id, evento, titulo, cuerpo, book_id)), daemon=True).start()
