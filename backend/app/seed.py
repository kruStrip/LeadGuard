"""Deterministic synthetic seed for local development and the academic demo.

All data is synthetic. No real personal data, tokens or CRM responses are used.
Run ``python -m app.cli seed`` (or ``python -m app.seed``) after migrations.
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import timedelta
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.adapters.secrets import get_secret_store
from app.core.clock import get_clock
from app.core.security import hash_password, payload_hash
from app.db.models import (
    AgentRun,
    AuditLog,
    Check,
    Company,
    DeliveryAttempt,
    Diagnostic,
    Event,
    Incident,
    IncidentLead,
    Integration,
    Lead,
    Membership,
    Notification,
    Outbox,
    Role,
    Source,
    SourceEvent,
    User,
    WorkerHeartbeat,
)
from app.modules.documents import service as documents
from app.modules.identity.permissions import ROLE_LABELS

SEED_COMPANIES = [
    ("demo-north", "ООО «Северный Ветер»", 1850.00),
    ("demo-kontur", "Студия «Контур»", 2400.00),
    ("demo-mayak", "Сервис «Маяк»", 1200.00),
]

DEMO_PASSWORD = "LeadGuard-demo-2026!"

ROLES = dict(ROLE_LABELS)

USERS = [
    # login, full name, role, company index (None = platform only)
    ("admin", "Администратор платформы", "owner", 0, True),
    ("owner", "Анна Владельцева", "owner", 0, False),
    ("support", "Сергей Поддержки", "support", 0, False),
    ("engineer", "Игорь Инженеров", "engineer", 0, False),
    ("analyst", "Мария Аналитикова", "analyst", 0, False),
    ("security", "Ольга Безопаснова", "security", 0, False),
    ("owner2", "Павел Второй", "owner", 1, False),
    ("engineer2", "Роман Второй", "engineer", 1, False),
    ("owner3", "Ксения Третья", "owner", 2, False),
]

SOURCE_SPECS = [
    (0, "Сайт: форма заявки", "web_form"),
    (0, "Лендинг: весенняя кампания", "web_form"),
    (1, "Сайт студии", "web_form"),
    (1, "Партнёрский API", "backend"),
    (2, "Сервис «Маяк»: виджет", "simulator"),
]

FIRST_NAMES = [
    "Александр",
    "Мария",
    "Иван",
    "Елена",
    "Дмитрий",
    "Ольга",
    "Сергей",
    "Анна",
    "Павел",
    "Татьяна",
]
LAST_NAMES = [
    "Смирнов",
    "Иванова",
    "Кузнецов",
    "Попова",
    "Соколов",
    "Лебедева",
    "Новиков",
    "Козлова",
    "Морозов",
    "Петрова",
]
COMMENTS = [
    "Интересует консультация по услуге.",
    "Прошу перезвонить в рабочее время.",
    "Нужен расчёт стоимости для команды.",
    "Заявка с лендинга, прошу связаться.",
    "Повторное обращение по прошлому проекту.",
    "Хочу узнать сроки и условия.",
]


def seed_roles(db: Session) -> dict[str, Role]:
    roles: dict[str, Role] = {}
    for code, name in ROLES.items():
        role = db.scalar(sa.select(Role).where(Role.code == code))
        if role is None:
            role = Role(code=code, name=name)
            db.add(role)
            db.flush()
        roles[code] = role
    return roles


def _upsert_user(db: Session, login: str, full_name: str, *, platform_admin: bool) -> User:
    user = db.scalar(sa.select(User).where(User.login == login))
    if user is None:
        user = User(
            login=login,
            full_name=full_name,
            email=f"{login}@example.invalid",
            password_hash=hash_password(DEMO_PASSWORD),
            platform_admin=platform_admin,
            status="ACTIVE",
        )
        db.add(user)
        db.flush()
    else:
        user.full_name = full_name
        user.platform_admin = platform_admin
        user.status = "ACTIVE"
        if not user.password_hash:
            user.password_hash = hash_password(DEMO_PASSWORD)
    return user


def _synthetic_payload(index: int, company_alias: str, source_name: str) -> dict:
    rng = random.Random(f"lead-{company_alias}-{index}")
    first = rng.choice(FIRST_NAMES)
    last = rng.choice(LAST_NAMES)
    email = f"lead{index}@example.invalid"
    return {
        "name": f"{last} {first}",
        "phone": f"+7900{index:07d}",
        "email": email,
        "comment": rng.choice(COMMENTS),
        "amount": rng.choice([15000, 25000, 40000, 65000, 90000]),
        "source": source_name,
        "synthetic": True,
        "batch": "seed",
    }


def _make_leads(
    db: Session,
    *,
    company: Company,
    integration: Integration,
    source: Source,
    count: int,
    company_index: int,
    now,
) -> list[Lead]:
    rng = random.Random(f"status-{company.company_alias}")
    statuses = (
        ["DELIVERED"] * 78
        + ["RECEIVED"] * 6
        + ["RETRY_SCHEDULED"] * 5
        + ["FAILED"] * 5
        + ["UNKNOWN"] * 3
        + ["MANUAL_REVIEW"] * 3
    )
    leads: list[Lead] = []
    for index in range(1, count + 1):
        received = now - timedelta(minutes=rng.randint(5, 60 * 24 * 30))
        payload = _synthetic_payload(index + company_index * 10_000, company.company_alias, source.name)
        digest = payload_hash(payload)
        status = rng.choice(statuses)
        attempt_count = 0 if status == "RECEIVED" else 1
        delivered_at = None
        crm_id = None
        verification = None
        failure_code = None
        failure_reason = None
        if status == "DELIVERED":
            delivered_at = received + timedelta(seconds=rng.randint(2, 180))
            crm_id = f"emulator-{uuid.uuid4().hex[:12]}"
            verification = "VERIFIED"
        elif status == "FAILED":
            failure_code = rng.choice(["auth_error", "rejected", "crm_unavailable"])
            failure_reason = "Синтетический сценарий отказа для демонстрации"
        elif status == "UNKNOWN":
            failure_code = "timeout_after_create"
            failure_reason = "Ответ CRM не получен; требуется сверка"
            verification = "pending"
        elif status == "MANUAL_REVIEW":
            failure_code = "verification_mismatch"
            verification = "MISMATCH"
        lead = Lead(
            company_id=company.id,
            integration_id=integration.id,
            source_event_id=f"seed-{company.company_alias}-{index}",
            trace_id=uuid.uuid4().hex,
            payload=payload,
            payload_hash=digest,
            occurred_at=received,
            received_at=received,
            status=status,
            crm_id=crm_id,
            crm_link=None,
            delivered_at=delivered_at,
            last_verified_at=delivered_at,
            verification_status=verification,
            failure_code=failure_code,
            failure_reason=failure_reason,
            attempt_count=attempt_count,
        )
        db.add(lead)
        leads.append(lead)
    db.flush()
    return leads


def _outbox_for(lead: Lead, now, status: str, attempt_no: int = 0) -> Outbox:
    due = now
    outbox_status = "PENDING"
    last_error = None
    if status == "DELIVERED":
        outbox_status = "DONE"
        due = lead.received_at
    elif status == "FAILED":
        outbox_status = "DEAD"
        last_error = lead.failure_code
    elif status == "RETRY_SCHEDULED":
        due = now + timedelta(minutes=5)
    elif status == "UNKNOWN":
        outbox_status = "DONE"
    elif status == "MANUAL_REVIEW":
        outbox_status = "DEAD"
        last_error = "manual_review"
    else:
        # Keep most RECEIVED leads ready for the publisher, but not all at once.
        due = now + timedelta(seconds=random.Random(lead.trace_id).randint(0, 600))
    return Outbox(
        company_id=lead.company_id,
        lead_id=lead.id,
        event_key=f"lead:{lead.id}:delivery",
        status=outbox_status,
        attempts=attempt_no,
        next_attempt_at=due,
        published_at=lead.received_at if outbox_status != "PENDING" else None,
        lease_until=None,
        last_error=last_error,
    )


def seed(force: bool = False, leads_per_company: int = 200) -> dict:
    now = get_clock().now()
    store = get_secret_store()
    summary: dict = {
        "companies": [],
        "users": [],
        "sources": [],
        "leads": 0,
        "password_hint": "см. docs/runbook",
    }

    from app.db.db import session_scope

    with session_scope() as db:
        roles = seed_roles(db)
        existing = list(
            db.scalars(
                sa.select(Company).where(
                    Company.company_alias.in_([c[0] for c in SEED_COMPANIES])
                )
            )
        )
        if existing and not force:
            summary["skipped"] = True
            summary["message"] = "seed companies already exist; use --force to rebuild synthetic data"
            summary["companies"] = [
                {"id": str(c.id), "name": c.name, "alias": c.company_alias} for c in existing
            ]
            return summary
        if existing and force:
            for company in existing:
                db.delete(company)
            db.flush()

        users: dict[str, User] = {}
        for login, full_name, _role, _company_index, admin in USERS:
            users[login] = _upsert_user(db, login, full_name, platform_admin=admin)
            summary["users"].append({"login": login, "full_name": full_name})
        db.flush()

        companies: list[Company] = []
        for alias, name, cpl in SEED_COMPANIES:
            company = Company(name=name, company_alias=alias, status="ACTIVE", cpl_rub=cpl)
            db.add(company)
            companies.append(company)
        db.flush()

        for login, _full_name, role_code, company_index, _admin in USERS:
            if company_index is None:
                continue
            company = companies[company_index]
            exists = db.scalar(
                sa.select(Membership).where(
                    Membership.company_id == company.id, Membership.user_id == users[login].id
                )
            )
            if exists is None:
                db.add(
                    Membership(
                        company_id=company.id,
                        user_id=users[login].id,
                        role_id=roles[role_code].id,
                    )
                )
        db.flush()

        for alias, name, _cpl in SEED_COMPANIES:
            company = next(c for c in companies if c.company_alias == alias)
            summary["companies"].append({"id": str(company.id), "name": name, "alias": alias})

        sources: list[Source] = []
        integrations: list[Integration] = []
        for company_index, source_name, source_type in SOURCE_SPECS:
            company = companies[company_index]
            secret = store.create(hint=f"seed-{company.company_alias}")
            source = Source(
                company_id=company.id,
                name=source_name,
                type=source_type,
                status="ACTIVE",
                config={},
                secret_ref=secret,
            )
            db.add(source)
            db.flush()
            integration = Integration(
                company_id=company.id,
                source_id=source.id,
                name=f"{source_name} → CRM",
                crm_type="emulator",
                status="ACTIVE",
                mapping={
                    "name": "name",
                    "phone": "phone",
                    "email": "email",
                    "comment": "comment",
                    "amount": "amount",
                },
                config={},
            )
            db.add(integration)
            db.flush()
            source.config = {"integration_id": str(integration.id)}
            sources.append(source)
            integrations.append(integration)
            summary["sources"].append(
                {
                    "id": str(source.id),
                    "company_id": str(company.id),
                    "name": source_name,
                    "integration_id": str(integration.id),
                }
            )

        all_leads: list[Lead] = []
        lead_index = 0
        for company_index, company in enumerate(companies):
            for offset, (spec_company, _name, _type) in enumerate(SOURCE_SPECS):
                if spec_company != company_index:
                    continue
                per_source = leads_per_company
                source = sources[offset]
                integration = integrations[offset]
                leads = _make_leads(
                    db,
                    company=company,
                    integration=integration,
                    source=source,
                    count=per_source,
                    company_index=company_index,
                    now=now,
                )
                all_leads.extend(leads)
                lead_index += len(leads)
        summary["leads"] = lead_index

        db.flush()
        for lead in all_leads:
            outbox = _outbox_for(lead, now, lead.status, attempt_no=lead.attempt_count)
            db.add(outbox)
            db.add(
                SourceEvent(
                    company_id=lead.company_id,
                    source_id=next(i.source_id for i in integrations if i.id == lead.integration_id),
                    source_event_id=lead.source_event_id,
                    payload_hash=lead.payload_hash,
                    received_at=lead.received_at,
                    lead_id=lead.id,
                )
            )
            if lead.status in {"DELIVERED", "FAILED", "UNKNOWN", "MANUAL_REVIEW"}:
                db.add(
                    DeliveryAttempt(
                        company_id=lead.company_id,
                        lead_id=lead.id,
                        attempt_no=1,
                        started_at=lead.received_at + timedelta(seconds=1),
                        ended_at=lead.received_at + timedelta(seconds=2),
                        http_code=(
                            201
                            if lead.status == "DELIVERED"
                            else (500 if lead.status == "FAILED" else None)
                        ),
                        outcome=(
                            "created"
                            if lead.status == "DELIVERED"
                            else "server_error"
                            if lead.status == "FAILED"
                            else "timeout"
                        ),
                        error_code=lead.failure_code,
                        safe_response={},
                        crm_id=lead.crm_id,
                        duration_ms=450,
                    )
                )
        db.flush()

        # Events: realistic volume and quality signals.
        for lead in all_leads:
            db.add(
                Event(
                    company_id=lead.company_id,
                    lead_id=lead.id,
                    trace_id=lead.trace_id,
                    event_type="ingest.accepted",
                    component="api",
                    observed_at=lead.received_at,
                    result="ok",
                    safe_details={"synthetic": True},
                )
            )
            if lead.status == "DELIVERED":
                db.add(
                    Event(
                        company_id=lead.company_id,
                        lead_id=lead.id,
                        trace_id=lead.trace_id,
                        event_type="delivery.delivered",
                        component="worker",
                        observed_at=lead.delivered_at,
                        result="ok",
                        safe_details={"crm_id": lead.crm_id},
                    )
                )
        rng = random.Random("seed-events")
        for company in companies:
            for _ in range(12):
                db.add(
                    Event(
                        company_id=company.id,
                        event_type="ingest.duplicate",
                        component="api",
                        observed_at=now - timedelta(minutes=rng.randint(10, 60 * 24 * 7)),
                        result="ok",
                        safe_details={"synthetic": True},
                    )
                )
            for _ in range(4):
                db.add(
                    Event(
                        company_id=company.id,
                        event_type="ingest.conflict",
                        component="api",
                        observed_at=now - timedelta(minutes=rng.randint(10, 60 * 24 * 7)),
                        result="error",
                        safe_details={"synthetic": True},
                    )
                )

        # Incidents, diagnostics and notifications.
        company = companies[0]
        failed = [
            lead
            for lead in all_leads
            if lead.company_id == company.id and lead.status == "FAILED"
        ][:10]
        unknown = [
            lead
            for lead in all_leads
            if lead.company_id == company.id and lead.status == "UNKNOWN"
        ][:6]
        incident_specs = [
            (
                "open-auth",
                "CRM отклоняет авторизацию",
                "auth_error",
                "OPEN",
                "SEV1",
                failed,
                "Проверить OAuth-токен и права интеграции; после исправления повторить заявки.",
                ["CRM возвращает 401 на создание заявки", "Интеграция не менялась за последние 24 часа"],
                ["Токен мог истечь или быть отозван"],
                ["Подтвердить статус токена в кабинете CRM"],
            ),
            (
                "investigating-timeout",
                "Таймауты после создания заявки",
                "timeout_after_create",
                "INVESTIGATING",
                "SEV2",
                unknown,
                "Не повторять создание вслепую: сначала выполнить сверку по external_id.",
                ["Часть заявок имеет статус UNKNOWN", "Ответ CRM не получен в пределах таймаута"],
                ["Запись могла быть создана в CRM, но ответ потерян"],
                ["Запустить reconciliation и подтвердить missing/verified"],
            ),
            (
                "resolved-verify",
                "Кратковременная недоступность CRM",
                "unavailable",
                "RESOLVED",
                "SEV3",
                [],
                "Инцидент закрыт после восстановления health-check интеграции.",
                ["Health-check CRM был недоступен 4 минуты", "Связь восстановлена"],
                ["Сетевой сбой на стороне CRM"],
                [],
            ),
        ]
        for (
            fingerprint,
            title,
            category,
            status,
            severity,
            affected,
            recommendation,
            facts,
            hypotheses,
            unknowns,
        ) in incident_specs:
            incident = Incident(
                company_id=company.id,
                fingerprint=fingerprint,
                title=title,
                category=category,
                severity=severity,
                status=status,
                opened_at=now - timedelta(hours=8 if status != "RESOLVED" else 72),
                last_seen_at=now - timedelta(minutes=15),
                closed_at=now - timedelta(hours=48) if status == "RESOLVED" else None,
                occurrence_count=len(affected) or 1,
                details={"synthetic": True},
            )
            db.add(incident)
            db.flush()
            for lead in affected:
                db.add(IncidentLead(company_id=company.id, incident_id=incident.id, lead_id=lead.id))
            db.add(
                Diagnostic(
                    company_id=company.id,
                    incident_id=incident.id,
                    category=category,
                    confidence="confirmed" if facts else "hypothesis",
                    facts=facts,
                    hypotheses=hypotheses,
                    unknowns=unknowns,
                    recommendation=recommendation,
                    ruleset_version="1.0",
                    event_refs=[],
                )
            )
            if status != "RESOLVED":
                db.add(
                    Notification(
                        company_id=company.id,
                        incident_id=incident.id,
                        channel="in_app",
                        dedupe_key=f"seed-incident-{fingerprint}",
                        title=title,
                        body=f"Инцидент {severity} требует внимания. {recommendation}",
                        status="UNREAD",
                        created_at=now - timedelta(hours=1),
                    )
                )

        # Monitoring history and worker heartbeats.
        for component in ("publisher", "delivery", "checks", "reconcile"):
            db.add(WorkerHeartbeat(component=component, last_seen_at=now, details={"seed": True}))
        check_types = [
            ("database", "UP"),
            ("queue", "UP"),
            ("worker", "UP"),
            ("publisher", "UP"),
            ("reconciliation", "UP"),
            ("freshness", "UP"),
            ("backup", "UNKNOWN"),
            ("storage", "UP"),
            ("api", "UP"),
        ]
        for index, (check_type, status) in enumerate(check_types):
            db.add(
                Check(
                    check_type=check_type,
                    checked_at=now - timedelta(seconds=index * 30),
                    status=status,
                    duration_ms=12 + index,
                    details={"seed": True},
                )
            )

        # A synthetic knowledge document and audit entries.
        status_doc, _created = documents.upload_and_scan(
            db,
            company_id=company.id,
            user_id=users["owner"].id,
            filename="Регламент обработки заявок.txt",
            content_type="text/plain",
            data=(
                "Синтетический регламент LeadGuard.\n"
                "1. Все заявки проходят подписанную приёмку.\n"
                "2. При неоднозначном ответе CRM сначала выполняется сверка.\n"
                "3. Повторная доставка не создаёт дубликаты.\n"
            ).encode(),
        )
        assert status_doc.status in {"ACCEPTED", "REJECTED"}
        for action, target_type in (
            ("seed.completed", "system"),
            ("company.created", "company"),
            ("integration.created", "integration"),
        ):
            db.add(
                AuditLog(
                    company_id=company.id,
                    actor_type="system",
                    action=action,
                    target_type=target_type,
                    target_id=str(company.id),
                    result="success",
                    occurred_at=now - timedelta(minutes=5),
                    safe_details={"synthetic": True},
                )
            )
        db.add(
            AgentRun(
                company_id=company.id,
                user_id=users["engineer"].id,
                agent_code="sysadmin",
                question="Почему заявки не доходят до CRM?",
                answer=(
                    "Подтверждённые факты: часть заявок получила 401 от CRM.\n"
                    "Гипотеза: токен интеграции отозван.\n"
                    "Рекомендация: проверить токен и выполнить сверку перед повтором."
                ),
                status="OK",
                model="deterministic",
                data_as_of=now,
                tool_calls=[{"tool": "incident_summary", "ok": True}],
            )
        )
        summary["document_id"] = str(status_doc.id)
        summary["incidents"] = 3
        summary["leads"] = lead_index
        db.flush()

    Path("var").mkdir(exist_ok=True)
    Path("var/seed-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":  # pragma: no cover - manual helper
    print(json.dumps(seed(), ensure_ascii=False, indent=2))
