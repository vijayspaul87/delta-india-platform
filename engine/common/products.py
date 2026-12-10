"""Product metadata cache: product_id <-> symbol, tick size, contract value.

Field names (id, symbol, tick_size, contract_value, contract_type, state) follow the
official client's usage; extra fields are kept as-is. Re-check against docs in Phase 2.
"""

from __future__ import annotations

import logging
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

from engine.common.delta.client import DeltaClient

log = logging.getLogger(__name__)


class Product(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    id: int
    symbol: str
    contract_type: str | None = None
    state: str | None = None
    tick_size: Decimal | None = None
    contract_value: Decimal | None = None
    description: str | None = None

    @field_validator("tick_size", "contract_value", mode="before")
    @classmethod
    def _to_decimal(cls, v: Any) -> Any:
        if v is None or v == "":
            return None
        return Decimal(str(v))


class UnknownProductError(KeyError):
    pass


class ProductCache:
    def __init__(self) -> None:
        self._by_id: dict[int, Product] = {}
        self._by_symbol: dict[str, Product] = {}

    def __len__(self) -> int:
        return len(self._by_id)

    def load(self, raw_products: list[dict[str, Any]]) -> None:
        by_id: dict[int, Product] = {}
        by_symbol: dict[str, Product] = {}
        skipped = 0
        for raw in raw_products:
            try:
                p = Product.model_validate(raw)
            except ValueError:
                skipped += 1
                continue
            by_id[p.id] = p
            by_symbol[p.symbol] = p
        # swap atomically so readers never see a half-built cache
        self._by_id, self._by_symbol = by_id, by_symbol
        if skipped:
            log.warning("skipped malformed products", extra={"count": skipped})

    async def refresh(self, client: DeltaClient) -> None:
        self.load(await client.get_products())
        log.info("product cache refreshed", extra={"count": len(self)})

    def by_id(self, product_id: int) -> Product:
        try:
            return self._by_id[product_id]
        except KeyError:
            raise UnknownProductError(product_id) from None

    def by_symbol(self, symbol: str) -> Product:
        try:
            return self._by_symbol[symbol]
        except KeyError:
            raise UnknownProductError(symbol) from None

    def symbols(self) -> list[str]:
        return sorted(self._by_symbol)

    def round_price(
        self, symbol: str, price: Decimal, mode: Literal["nearest", "down", "up"] = "nearest"
    ) -> Decimal:
        tick = self.by_symbol(symbol).tick_size
        if not tick:
            raise ValueError(f"{symbol} has no tick_size")
        rounding = {"nearest": ROUND_HALF_UP, "down": ROUND_DOWN, "up": ROUND_UP}[mode]
        return (price / tick).quantize(Decimal(1), rounding=rounding) * tick
