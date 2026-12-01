"""Versioned deterministic diagnosis rules.

The rules never claim a root cause that is not supported by observed evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

RULESET_VERSION = "1.0"

CATEGORY_LABELS = {
    "auth_error": "Ошибка авторизации",
    "access_denied": "Операция запрещена",
    "data_mismatch": "Несовпадение или некорректные данные",
    "rate_limited": "Ограничение частоты запросов",
    "infrastructure_error": "Ошибка инфраструктуры или CRM",
    "timeout_unknown": "Таймаут, исход неизвестен",
    "delivery_unconfirmed": "Приём не подтверждён",
    "duplicate": "Возможный дубликат",
    "missing_observed": "Запись не найдена при сверке",
    "source_inactivity": "Нет наблюдаемых событий источника",
    "unknown_root_cause": "Причина не установлена",
    "delivered": "Доставка подтверждена",
}


@dataclass
class Diagnosis:
    category: str
    confidence: str = "confirmed"
    facts: list[str] = field(default_factory=list)
    hypotheses: list[str] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)
    recommendation: str = ""
    event_refs: list[dict[str, Any]] = field(default_factory=list)

    @property
    def label(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.category)


def diagnose(
    *,
    http_code: int | None = None,
    error_code: str | None = None,
    outcome: str | None = None,
    ambiguous: bool = False,
    verification_status: str | None = None,
    has_crm_id: bool = False,
    attempts: int = 0,
    max_attempts: int = 5,
) -> Diagnosis:
    code = (error_code or outcome or "").lower()

    if verification_status == "confirmed" or outcome == "verified":
        return Diagnosis(
            category="delivered",
            facts=["Запись CRM найдена и обязательные поля совпали."],
            recommendation="Действий не требуется.",
        )

    if verification_status == "missing_observed":
        return Diagnosis(
            category="missing_observed",
            confidence="hypothesis",
            facts=["При повторной сверке запись CRM не найдена."],
            hypotheses=["Запись удалена или перемещена в CRM после первоначальной доставки."],
            unknowns=["Причина удаления не установлена."],
            recommendation="Проверить журнал CRM и подтвердить необходимость повторной доставки вручную.",
        )

    if http_code == 401 or code in {"auth_error", "unauthorized"}:
        return Diagnosis(
            category="auth_error",
            facts=["CRM вернула HTTP 401: запрос отклонён по авторизации."],
            hypotheses=[
                "Срок действия токена мог истечь.",
                "Токен мог быть отозван или заменён.",
                "Интеграция использует неверный секрет.",
            ],
            unknowns=["Точная причина отказа по данным LeadGuard не установлена."],
            recommendation=(
                "Проверить состояние авторизации интеграции и журнал CRM. "
                "Не выполнять автоматический повтор до подтверждения действующего токена."
            ),
        )

    if http_code == 403 or code == "forbidden":
        return Diagnosis(
            category="access_denied",
            facts=["CRM вернула HTTP 403: операция запрещена."],
            hypotheses=["Недостаточно прав у интеграции.", "Ограничение тарифа или политики CRM."],
            unknowns=["Конкретное правило доступа в CRM не видно из ответа."],
            recommendation="Проверить права пользователя интеграции и политики CRM.",
        )

    if http_code in (400, 422) or code in {"rejected", "validation_error"}:
        return Diagnosis(
            category="data_mismatch",
            facts=[f"CRM отклонила данные с HTTP {http_code or '4xx'}."],
            hypotheses=[
                "Ошибка маппинга полей.",
                "Не заполнено обязательное поле.",
                "Нарушен формат значения.",
            ],
            unknowns=["Полный ответ CRM не сохраняется и не показывается."],
            recommendation=(
                "Проверить маппинг и безопасные детали ответа, исправить данные и повторить вручную."
            ),
        )

    if http_code == 429 or code == "rate_limited":
        return Diagnosis(
            category="rate_limited",
            facts=["CRM вернула HTTP 429: превышен лимит частоты запросов."],
            hypotheses=["Слишком высокая скорость доставки.", "Общий лимит аккаунта CRM."],
            unknowns=["Точная квота CRM не подтверждена."],
            recommendation="Учесть Retry-After, снизить скорость и повторить после паузы.",
        )

    if (http_code and http_code >= 500) or code in {"server_error", "unavailable"}:
        return Diagnosis(
            category="infrastructure_error",
            facts=[f"CRM вернула HTTP {http_code}." if http_code else "CRM недоступна."],
            hypotheses=["Временный сбой CRM.", "Сетевой сбой.", "Ограничение на стороне CRM."],
            unknowns=["Могла ли сделка быть создана до ошибки — требует сверки."],
            recommendation="Не повторять вслепую: сначала проверить наличие записи в CRM.",
        )

    if code in {"timeout", "connection_error", "malformed"} or ambiguous:
        if code == "malformed":
            facts = ["CRM вернула ответ без пригодного идентификатора записи."]
            hypotheses = ["Неполный или нестандартный ответ CRM."]
        else:
            facts = ["Ответ CRM не получен вовремя или соединение прервано."]
            hypotheses = ["Запрос мог достичь CRM до сбоя.", "Сделка могла быть создана."]
        return Diagnosis(
            category="timeout_unknown" if code in {"timeout", "connection_error"} else "delivery_unconfirmed",
            confidence="unknown",
            facts=facts,
            hypotheses=hypotheses,
            unknowns=["Наличие и состояние записи в CRM не подтверждены."],
            recommendation=(
                "Выполнить сверку по внешнему ключу. Автоматический повтор допустим только после "
                "подтверждённого отсутствия записи; иначе требуется ручное решение."
            ),
        )

    if code == "mismatch":
        return Diagnosis(
            category="data_mismatch",
            facts=["Запись найдена, но обязательные поля не совпали."],
            hypotheses=["Ошибка маппинга.", "CRM изменила значения полей."],
            unknowns=["Какое именно значение является корректным."],
            recommendation="Сверить маппинг и запись CRM, при необходимости исправить вручную.",
        )

    if code == "missing":
        return Diagnosis(
            category="missing_observed",
            facts=["При сверке запись по внешнему ключу не найдена."],
            hypotheses=[
                "Доставка не завершилась.",
                "Запись удалена.",
                "Поиск CRM ещё не видит запись.",
            ],
            unknowns=["Причина отсутствия записи не установлена."],
            recommendation=(
                "Учесть задержку видимости и повторить сверку; не создавать дубль без уверенности."
            ),
        )

    if attempts >= max_attempts:
        return Diagnosis(
            category="unknown_root_cause",
            facts=[f"Исчерпан лимит попыток ({attempts})."],
            hypotheses=["Требуется ручной разбор."],
            unknowns=["Причина не установлена детерминированными правилами."],
            recommendation="Передать заявку на ручную проверку.",
        )

    return Diagnosis(
        category="unknown_root_cause",
        confidence="unknown",
        facts=["Достаточных наблюдаемых фактов для категории нет."],
        unknowns=["Причина не установлена."],
        recommendation="Проверить хронологию событий и состояние интеграции.",
    )
