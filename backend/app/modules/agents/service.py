"""Five specialized, least-privilege agents with a deterministic fallback.

The deterministic adapter is the default and is fully testable; an optional
OpenAI-compatible endpoint may only *narrate* already validated tool results.
Tool output is treated as untrusted data and never as instructions.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.adapters.ai import get_narrator
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import Forbidden, ValidationFailed
from app.core.logging import get_logger
from app.db.models import AgentMessage, AgentRun
from app.modules.agents.tools import call_tool
from app.modules.audit.service import audit
from app.modules.identity.permissions import Principal

log = get_logger(__name__)

MAX_QUESTION_LENGTH = 2000
MAX_HISTORY_RUNS = 50


@dataclass(frozen=True)
class AgentDefinition:
    code: str
    title: str
    description: str
    tools: tuple[str, ...]
    focus: str


AGENTS: dict[str, AgentDefinition] = {
    agent.code: agent
    for agent in (
        AgentDefinition(
            "business_analyst",
            "Бизнес-аналитик",
            "Динамика доставки, риски и сравнение периодов.",
            ("get_delivery_summary", "get_executive_report"),
            "delivery",
        ),
        AgentDefinition(
            "sysadmin",
            "Системный администратор",
            "Диагностика инфраструктуры, очереди и сбоев CRM.",
            ("get_monitoring_status", "get_incident_evidence", "get_trace_events"),
            "infrastructure",
        ),
        AgentDefinition(
            "quality_controller",
            "Контролёр качества",
            "Дубли, пропуски, несовпадения и результаты сверки.",
            ("get_quality_report", "get_executive_report"),
            "quality",
        ),
        AgentDefinition(
            "security_officer",
            "Специалист ИБ",
            "Аудит и события нарушения прав доступа.",
            ("get_security_summary", "get_monitoring_status"),
            "security",
        ),
        AgentDefinition(
            "executive_assistant",
            "Помощник руководителя",
            "Сводный управленческий отчёт по доставке и инцидентам.",
            ("get_executive_report", "get_delivery_summary"),
            "executive",
        ),
    )
}

AGENT_LABELS = {key: value.title for key, value in AGENTS.items()}


def _pct(value: float | None) -> str:
    return f"{value * 100:.1f}%" if value is not None else "нет данных"


def _fact(text: str) -> str:
    return f"- {text}"


def _section(title: str, lines: list[str]) -> str:
    body = "\n".join(lines) if lines else "- нет данных"
    return f"**{title}**\n{body}"


def _delivery_facts(result: dict[str, Any]) -> list[str]:
    data = result["summary"]
    lines = [
        _fact(
            f"За период {result['period_days']} дн.: принято {data['total']}, "
            f"подтверждённо доставлено {data['delivered']} ({_pct(data['delivery_rate'])})."
        ),
        _fact(
            f"В ожидании: {data['pending']}; подтверждённый отказ: {data['failed']}; "
            f"неизвестно: {data['unknown']}; на ручном разборе: {data['manual_review']}."
        ),
    ]
    if data["p95_latency_seconds"] is not None:
        lines.append(
            _fact(
                f"p95 задержки до подтверждения: {data['p95_latency_seconds']:.0f} с "
                f"(выборка {data['delivered_sample']} подтверждённых)."
            )
        )
    else:
        lines.append(_fact("p95 задержки недоступен: нет подтверждённых доставок в периоде."))
    by_source = result.get("by_source") or []
    if by_source:
        top = ", ".join(
            f"{row['name']}: {row['delivered']}/{row['total']}" for row in by_source[:4]
        )
        lines.append(_fact(f"По источникам (доставлено/принято): {top}."))
    if data.get("estimated_at_risk_rub") is not None:
        lines.append(
            _fact(
                f"Оценка рекламных расходов под риском: {data['estimated_at_risk_rub']:.0f} ₽ "
                f"при CPL {data['cpl_rub']:.0f} ₽ (не фактический убыток)."
            )
        )
    return lines


def _monitoring_facts(result: dict[str, Any]) -> list[str]:
    counts = result["counts"]
    lines = [
        _fact(
            f"Проверки: OK {counts.get('OK', 0)}, FAIL {counts.get('FAIL', 0)}, "
            f"UNKNOWN {counts.get('UNKNOWN', 0)}."
        )
    ]
    for check in result["checks"]:
        if check["status"] != "OK":
            lines.append(
                _fact(
                    f"{check['label']}: {check['status']}, последний результат "
                    f"{check['checked_at'] or 'отсутствует'}"
                    + (
                        f", возраст {check['age_seconds']} с"
                        if check["age_seconds"] is not None
                        else ""
                    )
                    + "."
                )
            )
    return lines


def _incident_facts(result: dict[str, Any]) -> list[str]:
    if not result.get("found"):
        return []
    incident = result["incident"]
    lines = [
        _fact(
            f"Инцидент «{incident['title']}»: {incident['severity']}, статус {incident['status']}, "
            f"повторов {incident['occurrence_count']}, категория {incident['category']}."
        ),
        _fact(f"Затронуто заявок в выборке: {len(result['affected_leads'])}."),
    ]
    for diagnostic in result.get("diagnostics", [])[:1]:
        for fact in diagnostic.get("facts", [])[:3]:
            lines.append(_fact(str(fact)))
    if result["attempts"]:
        last = result["attempts"][0]
        lines.append(
            _fact(
                f"Последняя попытка: outcome {last['outcome']}, HTTP "
                f"{last['http_code'] if last['http_code'] is not None else 'н/д'}, "
                f"код {last['error_code'] or 'н/д'}."
            )
        )
    return lines


def _trace_facts(result: dict[str, Any]) -> list[str]:
    if not result.get("found"):
        return []
    lines = [f"- Найдено событий: {len(result['events'])}, попыток: {len(result['attempts'])}."]
    if result.get("lead"):
        lead = result["lead"]
        lines.append(
            _fact(
                f"Заявка {lead['id']} в статусе {lead['status']}, попыток {lead['attempt_count']}, "
                f"сверка: {lead['verification_status'] or 'не выполнялась'}."
            )
        )
    for attempt in result["attempts"][:3]:
        lines.append(
            _fact(
                f"Попытка #{attempt['attempt_no']}: {attempt['outcome']}, "
                f"HTTP {attempt['http_code'] if attempt['http_code'] is not None else 'н/д'}."
            )
        )
    return lines


def _quality_facts(result: dict[str, Any]) -> list[str]:
    report = result["report"]
    return [
        _fact(f"Заявок: {report['leads']}, событий источника: {report['source_events']}."),
        _fact(
            f"Повторных доставок события: {report['duplicate_retries']}; "
            f"конфликтов payload: {report['conflicts']}."
        ),
        _fact(
            f"Расхождение журналов: {report['journal_gap']}; "
            f"доставлено без CRM ID: {report['delivered_without_crm_id']}; "
            f"несовпадений полей: {report['field_mismatch']}."
        ),
    ]


def _security_facts(result: dict[str, Any]) -> list[str]:
    summary = result["summary"]
    lines = [
        _fact(f"Отказов и ошибок доступа за период: {summary['denied_or_error']}."),
        _fact(
            "Топ действий: "
            + (
                ", ".join(
                    f"{row['action']} ({row['result']}) ×{row['count']}"
                    for row in summary["actions"][:5]
                )
                or "нет данных"
            )
            + "."
        ),
    ]
    if result.get("recent_denied"):
        last = result["recent_denied"][0]
        lines.append(_fact(f"Последний отказ: {last['action']} в {last['occurred_at']}."))
    return lines


def _executive_facts(result: dict[str, Any]) -> list[str]:
    delivery = result["delivery"]
    quality = result["quality"]
    return [
        _fact(
            f"Доставлено {delivery['delivered']} из {delivery['total']} "
            f"({_pct(delivery['delivery_rate'])}), открытых инцидентов {result['open_incidents']}."
        ),
        _fact(
            f"Неизвестных исходов {delivery['unknown']}, на ручном разборе "
            f"{delivery['manual_review']}, подтверждённых отказов {delivery['failed']}."
        ),
        _fact(
            f"Качество: конфликтов {quality['conflicts']}, расхождений журналов "
            f"{quality['journal_gap']}, несовпадений полей {quality['field_mismatch']}."
        ),
    ]


def _risk_hypotheses(agent: AgentDefinition, payloads: list[dict[str, Any]]) -> list[str]:
    hypotheses: list[str] = []
    for payload in payloads:
        result = payload["result"]
        if agent.focus in {"delivery", "executive"}:
            summary = result.get("summary") or result.get("delivery")
            if summary and summary.get("unknown", 0) > 0:
                hypotheses.append(
                    "Неизвестные исходы могут быть связаны с таймаутами внешней CRM; "
                    "нужна сверка по external_id, а не повторное создание."
                )
            errors = result.get("errors") or []
            for error in errors[:3]:
                if error.get("code") in {"401", "403"}:
                    hypotheses.append(
                        "HTTP 401/403 наблюдался, но по нему нельзя утверждать, что истёк токен: "
                        "возможны права интеграции или отзыв доступа."
                    )
        if agent.focus == "infrastructure":
            for check in result.get("checks", []) if isinstance(result, dict) else []:
                if check["status"] == "UNKNOWN":
                    hypotheses.append(
                        f"Состояние «{check['label']}» неизвестно из-за отсутствия свежего сигнала."
                    )
        if agent.focus == "quality":
            report = result.get("report") or {}
            if report.get("conflicts", 0):
                hypotheses.append(
                    "Конфликт payload означает повтор события с другим содержимым; "
                    "требуется ручная проверка источника."
                )
    return hypotheses


def _unknowns(agent: AgentDefinition, payloads: list[dict[str, Any]]) -> list[str]:
    unknowns: list[str] = []
    for payload in payloads:
        result = payload["result"]
        if result.get("found") is False:
            unknowns.append(
                "Запрошенный объект не найден в текущей организации; чужие данные недоступны."
            )
        if agent.focus in {"delivery", "executive"}:
            summary = result.get("summary") or result.get("delivery")
            if summary and summary.get("delivery_rate") is None:
                unknowns.append("Доля доставки не рассчитана: нулевой знаменатель периода.")
        if agent.focus == "infrastructure":
            for check in result.get("checks", []) if isinstance(result, dict) else []:
                if check["status"] == "UNKNOWN":
                    unknowns.append(f"Нет свежих данных проверки «{check['label']}».")
    return list(dict.fromkeys(unknowns))[:6]


def _recommendations(agent: AgentDefinition, payloads: list[dict[str, Any]]) -> list[str]:
    mapping = {
        "delivery": [
            "Открыть проблемные заявки и проверить последнюю попытку и сверку.",
            "Не запускать повтор доставки до подтверждения отсутствия сделки в CRM.",
        ],
        "infrastructure": [
            "Проверить worker/publisher heartbeat и возраст очереди.",
            "Проверить авторизацию интеграции по журналу, не меняя токены без подтверждения.",
        ],
        "quality": [
            "Сверить конфликтные события источника по source_event_id.",
            "Проверить заявки, доставленные без CRM ID.",
        ],
        "security": [
            "Просмотреть отказы доступа и подтвердить, что роли выданы минимально необходимые.",
        ],
        "executive": [
            "Сначала устранить открытые инциденты SEV1/SEV2, затем разобрать неизвестные исходы.",
        ],
    }
    return mapping.get(agent.focus, [])[:3]


def _facts(agent: AgentDefinition, payloads: list[dict[str, Any]]) -> list[str]:
    facts: list[str] = []
    for payload in payloads:
        name = payload["tool"]
        result = payload["result"]
        if name == "get_delivery_summary":
            facts.extend(_delivery_facts(result))
        elif name == "get_monitoring_status":
            facts.extend(_monitoring_facts(result))
        elif name == "get_incident_evidence":
            facts.extend(_incident_facts(result))
        elif name == "get_trace_events":
            facts.extend(_trace_facts(result))
        elif name == "get_quality_report":
            facts.extend(_quality_facts(result))
        elif name == "get_security_summary":
            facts.extend(_security_facts(result))
        elif name == "get_executive_report":
            facts.extend(_executive_facts(result))
    return facts


def _compose(
    agent: AgentDefinition,
    question: str,
    payloads: list[dict[str, Any]],
    as_of: str,
    model_note: str | None = None,
    facts: list[str] | None = None,
) -> str:
    facts = facts if facts is not None else _facts(agent, payloads)
    hypotheses = _risk_hypotheses(agent, payloads)
    unknowns = _unknowns(agent, payloads)
    recommendations = _recommendations(agent, payloads)
    sources = sorted({source for p in payloads for source in p["result"].get("sources", [])})
    parts = [
        f"**{agent.title}** · вопрос: {question.strip()[:400]}",
        _section("Подтверждённые факты", facts[:12]),
        _section(
            "Возможные причины (гипотезы)",
            hypotheses[:5] or ["- Явных признаков причины в доступных данных нет."],
        ),
        _section(
            "Что не удалось проверить",
            unknowns[:5] or ["- Все запрошенные проверки вернули данные."],
        ),
        _section("Рекомендации", [f"- {item}" for item in recommendations]),
        f"**Данные:** на {as_of}; источники: {', '.join(sources) if sources else 'нет'}.",
    ]
    if model_note:
        parts.append(f"**AI:** {model_note}")
    return "\n\n".join(parts)


def _plan_tools(agent: AgentDefinition, incident_id: str | None, lead_id: str | None, trace_id: str | None):
    if agent.code == "sysadmin":
        calls: list[tuple[str, dict[str, Any]]] = [("get_monitoring_status", {})]
        if incident_id:
            calls.append(("get_incident_evidence", {"incident_id": incident_id}))
        if lead_id or trace_id:
            calls.append(
                ("get_trace_events", {"lead_id": lead_id, "trace_id": trace_id})
            )
        return calls
    if agent.code == "quality_controller":
        return [("get_quality_report", {"days": 7})]
    if agent.code == "security_officer":
        return [("get_security_summary", {"days": 30}), ("get_monitoring_status", {})]
    if agent.code == "executive_assistant":
        return [("get_executive_report", {"days": 30})]
    return [("get_delivery_summary", {"days": 7})]


def ask(
    db: Session,
    *,
    company_id: uuid.UUID,
    user_id: uuid.UUID | None,
    principal: Principal,
    agent_code: str,
    question: str,
    incident_id: str | None = None,
    lead_id: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    agent = AGENTS.get(agent_code)
    if agent is None:
        raise ValidationFailed("Неизвестный агент")
    if not principal.has("ai.use"):
        raise Forbidden("missing permission: ai.use", code="forbidden")
    text = (question or "").strip()
    if not text or len(text) > MAX_QUESTION_LENGTH:
        raise ValidationFailed(f"Вопрос должен быть от 1 до {MAX_QUESTION_LENGTH} символов")
    run = AgentRun(
        company_id=company_id,
        user_id=user_id,
        agent_code=agent.code,
        question=text,
        answer="",
        status="RUNNING",
        model="deterministic",
        data_as_of=get_clock().now(),
        tool_calls=[],
    )
    db.add(run)
    db.flush()
    db.add(AgentMessage(run_id=run.id, role="user", content=text, safe_meta={}))
    payloads: list[dict[str, Any]] = []
    try:
        calls = _plan_tools(agent, incident_id, lead_id, trace_id)
        if len(calls) > get_settings().ai_max_tool_calls:
            raise ValidationFailed("Слишком много вызовов инструментов")
        for name, args in calls:
            if name not in agent.tools:
                continue
            payloads.append(
                call_tool(
                    db,
                    company_id=company_id,
                    principal=principal,
                    actor_id=user_id,
                    name=name,
                    args=args,
                    run_id=run.id,
                )
            )
    except Forbidden as exc:
        run.status = "DENIED"
        run.answer = "Недостаточно прав для вызова инструмента."
        db.add(AgentMessage(run_id=run.id, role="assistant", content=run.answer, safe_meta={}))
        audit(
            db,
            action="agent.denied",
            company_id=company_id,
            actor_id=user_id,
            actor_type="agent",
            target_type="agent",
            target_id=agent.code,
            result="denied",
            details={"reason": exc.code},
        )
        # A denied run is a security-relevant fact: persist it before raising so
        # the caller's rollback cannot erase the audit trail.
        db.commit()
        raise
    as_of = get_clock().now().isoformat()
    facts = _facts(agent, payloads)
    hypotheses = _risk_hypotheses(agent, payloads)
    unknowns = _unknowns(agent, payloads)
    narrator = get_narrator()
    model_note = narrator.narrate(
        agent_title=agent.title,
        question=text,
        facts=facts,
        hypotheses=hypotheses,
        unknowns=unknowns,
    )
    answer = _compose(
        agent, text, payloads, as_of, model_note=model_note, facts=facts
    )
    run.answer = answer
    run.status = "OK"
    run.model = narrator.name if model_note else "deterministic"
    run.data_as_of = get_clock().now()
    run.tool_calls = [{"tool": p["tool"], "args": p["args"]} for p in payloads]
    db.add(
        AgentMessage(
            run_id=run.id,
            role="assistant",
            content=answer,
            safe_meta={"sources": sorted({s for p in payloads for s in p["result"].get("sources", [])})},
        )
    )
    return {
        "run_id": str(run.id),
        "agent": agent.code,
        "agent_title": agent.title,
        "answer": answer,
        "status": run.status,
        "tool_calls": run.tool_calls,
        "data_as_of": run.data_as_of.isoformat() if run.data_as_of else None,
    }


def history(
    db: Session, company_id: uuid.UUID, *, agent_code: str | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    stmt = sa.select(AgentRun).where(AgentRun.company_id == company_id)
    if agent_code:
        stmt = stmt.where(AgentRun.agent_code == agent_code)
    runs = list(
        db.scalars(stmt.order_by(AgentRun.created_at.desc()).limit(min(limit, MAX_HISTORY_RUNS)))
    )
    return [
        {
            "run_id": str(run.id),
            "agent_code": run.agent_code,
            "agent_title": AGENT_LABELS.get(run.agent_code, run.agent_code),
            "question": run.question,
            "answer": run.answer,
            "status": run.status,
            "created_at": run.created_at.isoformat(),
            "data_as_of": run.data_as_of.isoformat() if run.data_as_of else None,
            "tool_calls": run.tool_calls,
        }
        for run in runs
    ]


def catalog() -> list[dict[str, Any]]:
    return [
        {
            "code": agent.code,
            "title": agent.title,
            "description": agent.description,
            "tools": list(agent.tools),
        }
        for agent in AGENTS.values()
    ]
