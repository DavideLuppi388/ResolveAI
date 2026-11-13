import enum


class MessageRole(str, enum.Enum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class CompanyRole(str, enum.Enum):
    """Ruolo di un utente dentro UNA azienda (chi puo' gestire documenti e FAQ)."""

    ADMIN = "admin"    # gestisce documenti, FAQ e membri
    EDITOR = "editor"  # gestisce documenti e FAQ


class DocumentSourceType(str, enum.Enum):
    DOCUMENT = "document"  # PDF / DOCX / TXT
    FAQ = "faq"            # CSV question,answer,category


class DocumentStatus(str, enum.Enum):
    PENDING = "pending"        # riga creata, ingestion non ancora partita
    PROCESSING = "processing"  # ingestion in corso
    READY = "ready"            # chunk presenti in Qdrant
    FAILED = "failed"          # ingestion fallita (vedi documents.error)


def enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    """Salva nel DB i valori ("user") e non i nomi ("USER") degli enum."""
    return [member.value for member in enum_cls]
