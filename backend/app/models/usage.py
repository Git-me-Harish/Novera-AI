"""Daily usage per organization: model calls, tokens, estimated cost, requests."""
from __future__ import annotations

from sqlalchemy import BigInteger, Column, Date, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.dialects.postgresql import UUID

from app.db.session import Base


class UsageDaily(Base):
    """One row per organization, day, feature, model and payer.

    ``billed_to`` is "organization" when the call used the organization's
    own AI key (their bill) and "platform" otherwise. Request counters use
    an empty ``model`` and the "platform" payer.
    """

    __tablename__ = "usage_daily"

    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
                             primary_key=True)
    day = Column(Date, primary_key=True)
    feature = Column(String(40), primary_key=True)
    model = Column(String(200), primary_key=True, default="")
    billed_to = Column(String(16), primary_key=True, default="platform")
    calls = Column(BigInteger, nullable=False, default=0)
    prompt_tokens = Column(BigInteger, nullable=False, default=0)
    completion_tokens = Column(BigInteger, nullable=False, default=0)
    cached_tokens = Column(BigInteger, nullable=False, default=0)
    # Estimated from LLM_PRICING; calls of models with no price are counted
    # in unpriced_calls instead, so a total never pretends to be complete.
    cost_usd = Column(Numeric(14, 6), nullable=False, default=0)
    unpriced_calls = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
