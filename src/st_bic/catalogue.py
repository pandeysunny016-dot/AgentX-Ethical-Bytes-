"""Catalogue loading and validation (FR-01)."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from st_bic.constraints import Product
from st_bic.normalization import normalize_phrase

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "sku": ("sku", "id", "product_id", "item_id", "sku_id"),
    "category": ("category", "product_category", "type", "item_category"),
    "colour": ("colour", "color", "product_colour", "product_color"),
    "size": ("size", "product_size"),
    "price": ("price", "cost", "mrp", "amount"),
    "brand": ("brand", "make", "manufacturer"),
}


@dataclass
class CatalogueLoadReport:
    products: list[Product]
    sku_to_product: dict[str, Product]
    malformed_rows: list[dict[str, Any]] = field(default_factory=list)
    column_mapping: dict[str, str] = field(default_factory=dict)
    source_path: str = ""
    is_synthetic: bool = False


class CatalogueValidationError(ValueError):
    """Raised when the catalogue file is missing, unreadable, or lacks required columns."""


def load_catalogue(csv_path: str | Path) -> CatalogueLoadReport:
    """Load, validate, and normalize a catalogue CSV file (FR-01)."""
    path = Path(csv_path)
    if not path.exists() or not path.is_file():
        raise CatalogueValidationError(f"Catalogue file does not exist: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise CatalogueValidationError(f"Catalogue file has no header row: {path}")

        header_lookup = {h.strip().lower(): h for h in reader.fieldnames if h}
        column_mapping: dict[str, str] = {}
        missing_required: list[str] = []

        for canonical_col, candidates in COLUMN_ALIASES.items():
            matched_header = None
            for cand in candidates:
                if cand in header_lookup:
                    matched_header = header_lookup[cand]
                    break
            if matched_header is None:
                missing_required.append(canonical_col)
            else:
                column_mapping[canonical_col] = matched_header

        if missing_required:
            raise CatalogueValidationError(
                f"Catalogue {path} is missing required columns: {missing_required}. "
                f"Found headers: {reader.fieldnames}"
            )

        products: list[Product] = []
        sku_to_product: dict[str, Product] = {}
        malformed_rows: list[dict[str, Any]] = []

        for row_idx, row in enumerate(reader, start=2):
            raw_sku = (row.get(column_mapping["sku"]) or "").strip()
            if not raw_sku:
                malformed_rows.append({"row": row_idx, "reason": "Empty SKU", "data": dict(row)})
                continue
            if raw_sku in sku_to_product:
                malformed_rows.append(
                    {"row": row_idx, "reason": f"Duplicate SKU '{raw_sku}'", "data": dict(row)}
                )
                continue

            raw_price = (row.get(column_mapping["price"]) or "").strip().replace(",", "")
            try:
                price_val = float(raw_price)
                if price_val < 0:
                    raise ValueError("Negative price")
            except ValueError:
                malformed_rows.append(
                    {
                        "row": row_idx,
                        "reason": f"Unparseable or negative price '{raw_price}'",
                        "data": dict(row),
                    }
                )
                continue

            category = normalize_phrase(row.get(column_mapping["category"]) or "") or None
            colour = normalize_phrase(row.get(column_mapping["colour"]) or "") or None
            size = normalize_phrase(str(row.get(column_mapping["size"]) or "")) or None
            brand = normalize_phrase(row.get(column_mapping["brand"]) or "") or None

            product = Product(
                sku=raw_sku,
                category=category,
                colour=colour,
                size=size,
                price=price_val,
                brand=brand,
                raw=dict(row),
            )
            products.append(product)
            sku_to_product[raw_sku] = product

    if not products:
        raise CatalogueValidationError(f"Catalogue {path} contained zero valid product rows.")

    is_synthetic = "synthetic" in path.name.lower()
    return CatalogueLoadReport(
        products=products,
        sku_to_product=sku_to_product,
        malformed_rows=malformed_rows,
        column_mapping=column_mapping,
        source_path=str(path.resolve()),
        is_synthetic=is_synthetic,
    )
