from sqlalchemy.orm import DeclarativeBase


# La classe madre. Configura SQLAlchemy per tutte le altre classi che estendono questa.
class Base(DeclarativeBase):
    """Base class for all PostgreSQL ORM models."""
