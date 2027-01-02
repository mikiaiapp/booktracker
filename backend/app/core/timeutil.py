"""Horas para mostrar al usuario: el servidor corre en UTC, pero los avisos («reintento a las 08:30») deben salir en su hora."""
import os
import time
import datetime as _dt

_TZ_NAME = os.environ.get("APP_TZ", "Europe/Madrid")


def _tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(_TZ_NAME)
    except Exception:
        return _dt.timezone(_dt.timedelta(hours=1))   # sin base de zonas: hora de invierno de España


def hora_local(ts: float = None, fmt: str = "%H:%M") -> str:
    """Hora (por defecto HH:MM) de un instante Unix en la zona del usuario (Europe/Madrid, configurable con APP_TZ)."""
    ts = time.time() if ts is None else ts
    return _dt.datetime.fromtimestamp(ts, tz=_tz()).strftime(fmt)
