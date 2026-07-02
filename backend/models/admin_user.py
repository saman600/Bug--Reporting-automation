"""Admin user model."""
from datetime import datetime
import uuid

from pydantic import EmailStr, Field

from .base import BaseDocument, utcnow


class AdminUser(BaseDocument):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: EmailStr
    password_hash: str
    name: str = "Administrator"
    created_at: datetime = Field(default_factory=utcnow)
