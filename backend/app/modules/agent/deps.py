from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.agent.repository import AgentRepository, SqlAgentRepository


def get_agent_repository(session: AsyncSession = Depends(get_session)) -> AgentRepository:
    return SqlAgentRepository(session)
