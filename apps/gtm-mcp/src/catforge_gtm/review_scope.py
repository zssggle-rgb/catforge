"""Bind the last observation to the full authorized market, including missing rows."""

from .catalog import Digest, canonical_hash
from .market import MarketMember
from .market_size import MarketStudy


def market_week(study: MarketStudy, members: tuple[MarketMember, ...], own: frozenset[str], channel: str) -> Digest:
    week = study.windows.current[-1]
    rows = {r.sku: r.model_dump(mode="json") for r in study.observations if r.channel == channel and r.week == week}
    ledger = [[m.sku, m.model, m.brand, m.market, "own" if m.sku in own else "competitor", rows.get(m.sku)]
              for m in sorted(members, key=lambda m: m.sku)]
    return canonical_hash([channel, week, ledger])
