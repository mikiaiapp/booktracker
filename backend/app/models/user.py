from sqlalchemy import Column, String, Boolean, DateTime, Text
from sqlalchemy.sql import func
from app.models.base import Base
from app.core.crypto import EncryptedText
import uuid


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, nullable=False, index=True)
    username = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    is_verified = Column(Boolean, default=False)

    # 2FA
    totp_secret = Column(String, nullable=True)
    totp_enabled = Column(Boolean, default=False)
    email_otp_enabled = Column(Boolean, default=False)
    pending_otp = Column(String, nullable=True)
    pending_otp_expires = Column(DateTime, nullable=True)

    # Verificación del correo y recuperación de contraseña (enlaces con token aleatorio)
    verification_token = Column(String, nullable=True)
    reset_token = Column(String, nullable=True)
    reset_expires = Column(DateTime, nullable=True)

    created_at = Column(DateTime, server_default=func.now())
    last_login = Column(DateTime, nullable=True)
    avatar_color = Column(String, default="#6366f1")

    # API Keys & Settings
    # Cifradas en la base de datos (core/crypto.py)
    gemini_api_key = Column(EncryptedText, nullable=True)
    openai_api_key = Column(EncryptedText, nullable=True)
    anthropic_api_key = Column(EncryptedText, nullable=True)
    groq_api_key = Column(EncryptedText, nullable=True)
    preferred_model = Column(String, nullable=True)
    tts_voice = Column(String, default="alloy", nullable=True)
    tts_speed = Column(String, default="1.0", nullable=True)
    # Clave del atajo del iPhone: solo sirve para subir libros
    shortcut_token = Column(String, nullable=True, index=True)
    # Avisos propios: JSON {"eventos": {evento: {"app": bool, "webhook": bool}}, "webhook_url": str}
    notif_prefs = Column(Text, nullable=True)
    telegram_token = Column(EncryptedText, nullable=True)   # token del bot de Telegram del propio usuario (cifrado)
