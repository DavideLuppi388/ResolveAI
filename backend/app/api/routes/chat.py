import asyncio
import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from backend.app.api.deps import get_active_company, get_current_user, get_state, get_unit_of_work
from backend.app.core.config import settings
from backend.app.core.generation import answer_question
from backend.app.core.input_guard import GuardrailBlocked
from backend.app.core.state import AppState
from backend.app.models.chat import (
    ChatRequest,
    ChatResponse,
    ConversationOut,
    FeedbackRequest,
    MessageOut,
    SourceOut,
)
from backend.database.postgresql.models import Company, DocumentStatus, MessageRole, User
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

BLOCKED_ANSWER = "Sorry, I can't help with that request."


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
    # ogni domanda costa chiamate a OpenAI: limite per utente
    await state.rate_limiter.hit(f"chat-minute:{user.id}", settings.chat_per_minute, 60)
    await state.rate_limiter.hit(f"chat-day:{user.id}", settings.chat_per_day, 24 * 3600)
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
    documents = await uow.documents.list_by_company(company.id, status=DocumentStatus.READY)
    deps = state.rag_deps(
        company_id=str(company.id),
        language=company.language,
        company_name=company.name,
        company_documents=[d.name for d in documents],
    )

    started = time.perf_counter()
    blocked_by: str | None = None
    # Cio' che si salva: la domanda con gli eventuali dati sensibili mascherati dal guardrail.
    question = body.message
    try:
        # answer_question e' sincrono (OpenAI, Qdrant, Redis): in un thread, per non bloccare il server.
        result = await asyncio.to_thread(answer_question, body.message, history, deps)
        question = result.question or body.message
    except GuardrailBlocked as e:
        blocked_by, question = e.guardrail_name, e.question
    except Exception as e:  # noqa: BLE001
        logger.exception("Chat failed for company %s", company.slug)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The assistant is temporarily unavailable.") from e
    latency_ms = int((time.perf_counter() - started) * 1000)

    await uow.messages.create(
        conversation_id=conversation.id, role=MessageRole.USER, content=question, blocked_by=blocked_by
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

    if body.conversation_id is None:
        conversation.title = question[:60]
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
