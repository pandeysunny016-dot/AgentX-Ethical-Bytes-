"""Inverted slot indexes over the product catalogue (FR-02)."""
from __future__ import annotations

from dataclasses import dataclass, field

from st_bic.constraints import BudgetConstraint, Product


@dataclass
class CatalogueIndexes:
    """In-memory inverted slot indexes and constant-time SKU lookup (FR-02)."""

    universe: set[str] = field(default_factory=set)
    sku_to_product: dict[str, Product] = field(default_factory=dict)
    category_index: dict[str, set[str]] = field(default_factory=dict)
    colour_index: dict[str, set[str]] = field(default_factory=dict)
    size_index: dict[str, set[str]] = field(default_factory=dict)
    brand_index: dict[str, set[str]] = field(default_factory=dict)

    @classmethod
    def build(cls, products: list[Product]) -> CatalogueIndexes:
        idx = cls()
        for prod in products:
            sku = prod.sku
            idx.universe.add(sku)
            idx.sku_to_product[sku] = prod

            if prod.category:
                idx.category_index.setdefault(prod.category, set()).add(sku)
            if prod.colour:
                idx.colour_index.setdefault(prod.colour, set()).add(sku)
            if prod.size:
                idx.size_index.setdefault(prod.size, set()).add(sku)
            if prod.brand:
                idx.brand_index.setdefault(prod.brand, set()).add(sku)
        return idx

    def get_slot_index(self, slot: str) -> dict[str, set[str]]:
        if slot == "category":
            return self.category_index
        if slot == "colour":
            return self.colour_index
        if slot == "size":
            return self.size_index
        if slot == "brand":
            return self.brand_index
        raise ValueError(f"No categorical inverted index for slot: {slot}")

    def direct_scan_reference(
        self,
        category: str | None = None,
        colour: str | None = None,
        size: str | None = None,
        budget: BudgetConstraint | None = None,
        brand: str | None = None,
        negated_values: dict[str, set[str]] | None = None,
    ) -> set[str]:
        """Direct linear scan reference implementation for validating index intersections (FR-02, FR-05)."""
        matched: set[str] = set()
        neg = negated_values or {}
        for sku, prod in self.sku_to_product.items():
            if category is not None and prod.category != category:
                continue
            if colour is not None and prod.colour != colour:
                continue
            if size is not None and prod.size != size:
                continue
            if brand is not None and prod.brand != brand:
                continue
            if budget is not None and not budget.matches(prod.price):
                continue
            if prod.category and prod.category in neg.get("category", set()):
                continue
            if prod.colour and prod.colour in neg.get("colour", set()):
                continue
            if prod.size and prod.size in neg.get("size", set()):
                continue
            if prod.brand and prod.brand in neg.get("brand", set()):
                continue
            matched.add(sku)
        return matched
