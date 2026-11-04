from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.jobs.models import Job
from src.core.jobs.processors import BaseProcessor, ProcessorResult, register_processor
from src.modules.chat.client_agent import ClientAgent
from src.modules.chat.dependencies import build_chat_service
from src.modules.chat.schemas import ApplyAgreedTermsJobInput, ClientReplyJobInput
from src.modules.chat.service import APPLY_AGREED_TERMS_JOB, CLIENT_REPLY_JOB


@register_processor(CLIENT_REPLY_JOB)
class ClientReplyProcessor(BaseProcessor):
    """Idempotent: the unique reply_to_id makes re-runs return the stored reply."""

    def __init__(self, session: AsyncSession, agent: ClientAgent | None = None) -> None:
        super().__init__(session)
        self.agent = agent

    async def process(self, job: Job) -> ProcessorResult:
        data = ClientReplyJobInput.model_validate(job.input_data)
        service = await build_chat_service(self.session, agent=self.agent)
        reply = await service.generate_client_reply(
            data.order_id, data.user_message_id, data.user_id, now=datetime.now(UTC)
        )
        if reply is None:
            return ProcessorResult(result_data={"skipped": True})
        return ProcessorResult(result_data={"reply_message_id": str(reply.id)})


@register_processor(APPLY_AGREED_TERMS_JOB)
class ApplyAgreedTermsProcessor(BaseProcessor):
    """Runs when the client's deal message becomes visible; record_terms is an idempotent CAS."""

    async def process(self, job: Job) -> ProcessorResult:
        data = ApplyAgreedTermsJobInput.model_validate(job.input_data)
        service = await build_chat_service(self.session)
        applied = await service.apply_agreed_terms(data.order_id, data.user_id, data.terms)
        return ProcessorResult(result_data={"applied": applied})
