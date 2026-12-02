"""Role-based access control matrix and tenant-scope helpers."""

from __future__ import annotations

from dataclasses import dataclass

ROLE_LABELS = {
    "owner": "Владелец",
    "support": "Сопровождение",
    "engineer": "Техник",
    "analyst": "Аналитик",
    "security": "Информационная безопасность",
}

PERMISSIONS: dict[str, str] = {
    "leads.read": "Просмотр заявок",
    "leads.metadata": "Просмотр метаданных заявок",
    "leads.aggregate": "Агрегаты по заявкам",
    "leads.retry": "Повторная доставка",
    "leads.verify": "Запрос сверки",
    "sources.read": "Просмотр источников",
    "sources.write": "Изменение источников",
    "integrations.read": "Просмотр интеграций",
    "integrations.write": "Изменение интеграций и тест связи",
    "incidents.read": "Просмотр инцидентов",
    "incidents.write": "Управление инцидентами",
    "incidents.retry": "Восстановление по инциденту",
    "reports.read": "Просмотр отчётов",
    "reports.write": "Экспорт и отчёты",
    "documents.read": "Скачивание документов",
    "documents.write": "Загрузка документов",
    "documents.delete": "Удаление документов",
    "members.read": "Просмотр участников",
    "members.write": "Управление участниками",
    "audit.read": "Просмотр аудита",
    "monitoring.read": "Просмотр мониторинга",
    "analytics.read": "Просмотр аналитики",
    "demo.write": "Демо-лаборатория",
    "ai.use": "Использование AI-ассистента",
    "platform.admin": "Платформенная админка",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "owner": {
        "leads.read",
        "sources.read",
        "sources.write",
        "integrations.read",
        "integrations.write",
        "incidents.read",
        "reports.read",
        "reports.write",
        "documents.read",
        "documents.write",
        "documents.delete",
        "members.read",
        "members.write",
        "monitoring.read",
        "analytics.read",
        "ai.use",
        "demo.write",
    },
    "support": {
        "leads.read",
        "sources.read",
        "sources.write",
        "integrations.read",
        "integrations.write",
        "incidents.read",
        "reports.read",
        "reports.write",
        "documents.read",
        "documents.write",
        "ai.use",
        "demo.write",
    },
    "engineer": {
        "leads.read",
        "leads.retry",
        "leads.verify",
        "sources.read",
        "sources.write",
        "integrations.read",
        "integrations.write",
        "incidents.read",
        "incidents.write",
        "incidents.retry",
        "reports.read",
        "documents.read",
        "monitoring.read",
        "analytics.read",
        "ai.use",
        "demo.write",
    },
    "analyst": {
        "leads.aggregate",
        "sources.read",
        "integrations.read",
        "incidents.read",
        "reports.read",
        "reports.write",
        "documents.read",
        "analytics.read",
        "ai.use",
    },
    "security": {
        "leads.metadata",
        "sources.read",
        "integrations.read",
        "incidents.read",
        "incidents.write",
        "reports.read",
        "documents.read",
        "audit.read",
        "monitoring.read",
        "analytics.read",
        "ai.use",
    },
}

PLATFORM_PERMISSIONS = {"audit.read", "monitoring.read", "platform.admin"}

# Roles that may see raw lead payload/contact fields.
PAYLOAD_ROLES = {"owner", "support", "engineer"}


def permissions_for(role_codes: set[str], *, platform_admin: bool = False) -> set[str]:
    result: set[str] = set()
    for role in role_codes:
        result |= ROLE_PERMISSIONS.get(role, set())
    if platform_admin:
        result |= PLATFORM_PERMISSIONS
    return result


def can_view_payload(role_codes: set[str]) -> bool:
    return bool(role_codes & PAYLOAD_ROLES)


@dataclass(frozen=True)
class Principal:
    roles: frozenset[str]
    permissions: frozenset[str]
    platform_admin: bool = False

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        from app.core.errors import Forbidden

        if not self.has(permission):
            raise Forbidden(f"missing permission: {permission}", code="forbidden")

    @property
    def can_view_payload(self) -> bool:
        return can_view_payload(set(self.roles))
