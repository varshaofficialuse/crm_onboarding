from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.agent import Agent


class AssignmentService:
    """Atomically assigns a ticket to the active agent with the lowest load."""

    async def assign(self, ticket, session: AsyncSession):
        stmt = (
            select(Agent)
            .where(Agent.is_active.is_(True), Agent.current_load < Agent.max_load)
            .order_by(Agent.current_load, Agent.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        agent = (await session.scalars(stmt)).first()
        if not agent:
            return None
        agent.current_load += 1
        ticket.assigned_agent_id = agent.id
        await session.flush()
        return agent
