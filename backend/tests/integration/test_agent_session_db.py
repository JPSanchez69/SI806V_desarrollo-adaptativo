"""La sesión del asistente guarda los datos de la campaña (columna campana) en Postgres real."""

import uuid

from sqlalchemy import text

from app.modules.agent.repository import AgentSession, SqlAgentRepository
from tests.integration.test_db_flow import pytestmark  # noqa: F401


async def test_campana_de_la_sesion_se_guarda_y_se_lee(db_session):
    org = uuid.uuid4()
    await db_session.execute(
        text(
            "insert into organizations (id, name, currency, timezone) "
            "values (:id, 'IT Sesión', 'PEN', 'America/Lima')"
        ),
        {"id": org},
    )
    repo = SqlAgentRepository(db_session)
    s = AgentSession(organization_id=org)
    await repo.add_session(s)
    await db_session.flush()
    s.campana = {"presupuesto": 600.0, "dias": 14}
    await repo.save_session(s)
    await db_session.flush()
    leida = await repo.get_session(org, s.id)
    assert leida is not None and leida.campana == {"presupuesto": 600.0, "dias": 14}
