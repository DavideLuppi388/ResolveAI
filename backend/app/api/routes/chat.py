import asyncio
import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.api.deps import get_active_company, get_current_user, get_state, get_unit_of_work
from backend.app.core.config import settings
from backend.app.core.generation import answer_question
from backend.app.core.state import AppState
from backend.app.models.chat import (
    ChatRequest,
    ChatResponse,
    ConversationOut,
    FeedbackRequest,
    MessageOut,
    SourceOut,
)
from backend.database.postgresql.models import Company, MessageRole, User
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

BLOCKED_ANSWER = "Sorry, I can't help with that request."


def _guardrail_name(error: Exception) -> str | None:
    """Nome del guardrail se `error` e' un tripwire, altrimenti None.

    Si riconosce per nome di classe: importare `guardrails` costa ~8 secondi all'avvio.
    """
    if not any(c.__name__ == "GuardrailTripwireTriggered" for c in type(error).__mro__):
        return None
    info = getattr(getattr(error, "guardrail_result", None), "info", {}) or {}
    return str(info.get("guardrail_name", "unknown"))[:64]


# --------------------------------------------------------------------------- #
# Chat
# --------------------------------------------------------------------------- #
@router.post("/companies/{company_id}/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    company: Company = Depends(get_active_company),
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    state: AppState = Depends(get_state),
) -> ChatResponse:
    """Una domanda a UN'azienda. Il company_id del RAG e' quello del path, mai del body."""
    if body.conversation_id is not None:
        conversation = await uow.conversations.get_by_id(body.conversation_id)
        # 404 (non 403) se non e' tua: non si rivela l'esistenza di conversazioni altrui.
        if conversation is None or conversation.user_id != user.id or conversation.company_id != company.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    else:
        conversation = await uow.conversations.create(
            company_id=company.id, user_id=user.id, title=body.message[:60]
        )

    history = await uow.messages.get_history(conversation.id)
    deps = state.rag_deps(company_id=str(company.id), language=company.language)

    started = time.perf_counter()
    blocked_by: str | None = None
    try:
        # answer_question e' sincrono (OpenAI, Qdrant, Redis): in un thread, per non bloccare il server.
        result = await asyncio.to_thread(answer_question, body.message, history, deps)
    except Exception as e:  # noqa: BLE001
        blocked_by = _guardrail_name(e)
        if blocked_by is None:
            logger.exception("Chat failed for company %s", company.slug)
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, "The assistant is temporarily unavailable."
            ) from e
    latency_ms = int((time.perf_counter() - started) * 1000)

    await uow.messages.create(
        conversation_id=conversation.id, role=MessageRole.USER, content=body.message, blocked_by=blocked_by
    )
    if blocked_by is not None:
        # Domanda e rifiuto restano visibili nello storico, ma fuori dalla cronologia mandata al modello.
        answer = await uow.messages.create(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=BLOCKED_ANSWER,
            blocked_by=blocked_by,
            latency_ms=latency_ms,
        )
        sources: list[dict] = []
        answer_text = BLOCKED_ANSWER
    else:
        answer = await uow.messages.create(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=result.answer,
            citations=result.sources,
            retrieved=result.retrieved,
            model=settings.llm_model,
            latency_ms=latency_ms,
        )
        sources = result.sources
        answer_text = result.answer

    await uow.conversations.touch(conversation)
    await uow.commit()
    return ChatResponse(
        conversation_id=conversation.id,
        message_id=answer.id,
        answer=answer_text,
        sources=[SourceOut(**s) for s in sources],
        blocked_by=blocked_by,
    )


# --------------------------------------------------------------------------- #
# Storico e feedback (sempre e solo del proprietario)
# --------------------------------------------------------------------------- #
@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    company_id: uuid.UUID | None = None,
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
):
    return await uow.conversations.list_by_user(user_id=user.id, company_id=company_id)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
):
    conversation = await uow.conversations.get_by_id(conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    return await uow.messages.list_by_conversation(conversation_id)


@router.post("/messages/{message_id}/feedback", response_model=MessageOut)
async def set_feedback(
    message_id: uuid.UUID,
    body: FeedbackRequest,
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
):
    message = await uow.messages.get_owned(message_id, user.id)
    if message is None or message.role != MessageRole.ASSISTANT:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found.")
    await uow.messages.set_feedback(message.id, body.feedback)
    await uow.commit()
    return message
