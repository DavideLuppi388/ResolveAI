import re
import unicodedata

MAX_SLUG_LENGTH = 64


def slugify(text: str) -> str:
    """"Chicago Dutch Lions!" -> "chicago-dutch-lions"; "Caffè Società" -> "caffe-societa".

    Sempre un identificativo valido (2-64 caratteri, minuscole, numeri e trattini singoli).
    """
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:MAX_SLUG_LENGTH].strip("-")
    return slug if len(slug) >= 2 else "company"
