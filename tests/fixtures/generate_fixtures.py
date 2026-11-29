"""Generator and loader for clearly labeled synthetic test fixtures.

Per PRD Section 0 and Section 17 (Missing-Input Policy):
These fixtures are used ONLY when the official starter-kit files
(catalogue.csv, dev.jsonl) are not present in the workspace.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path


def generate_synthetic_fixtures(fixtures_dir: Path) -> tuple[Path, Path]:
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    catalogue_path = fixtures_dir / "synthetic_catalogue.csv"
    dev_path = fixtures_dir / "synthetic_dev.jsonl"

    products: list[dict[str, object]] = [
        # Running shoes (various brands, colours, sizes, prices)
        {"sku": "SHO-001", "category": "running shoes", "colour": "black", "size": "9", "price": 1800, "brand": "nike"},
        {"sku": "SHO-002", "category": "running shoes", "colour": "black", "size": "9", "price": 2400, "brand": "nike"},
        {"sku": "SHO-003", "category": "running shoes", "colour": "black", "size": "8", "price": 1750, "brand": "nike"},
        {"sku": "SHO-004", "category": "running shoes", "colour": "black", "size": "10", "price": 1900, "brand": "adidas"},
        {"sku": "SHO-005", "category": "running shoes", "colour": "white", "size": "9", "price": 1850, "brand": "nike"},
        {"sku": "SHO-006", "category": "running shoes", "colour": "white", "size": "9", "price": 2200, "brand": "adidas"},
        {"sku": "SHO-007", "category": "running shoes", "colour": "blue", "size": "9", "price": 1600, "brand": "puma"},
        {"sku": "SHO-008", "category": "running shoes", "colour": "blue", "size": "10", "price": 2800, "brand": "asics"},
        {"sku": "SHO-009", "category": "running shoes", "colour": "red", "size": "8", "price": 1450, "brand": "puma"},
        {"sku": "SHO-010", "category": "running shoes", "colour": "grey", "size": "9", "price": 3200, "brand": "asics"},
        {"sku": "SHO-011", "category": "running shoes", "colour": "green", "size": "7", "price": 1950, "brand": "reebok"},
        {"sku": "SHO-012", "category": "running shoes", "colour": "white", "size": "8", "price": 1500, "brand": "reebok"},

        # Sneakers
        {"sku": "SNK-001", "category": "sneakers", "colour": "white", "size": "9", "price": 2100, "brand": "nike"},
        {"sku": "SNK-002", "category": "sneakers", "colour": "white", "size": "9", "price": 1900, "brand": "adidas"},
        {"sku": "SNK-003", "category": "sneakers", "colour": "black", "size": "9", "price": 1700, "brand": "puma"},
        {"sku": "SNK-004", "category": "sneakers", "colour": "black", "size": "10", "price": 2500, "brand": "nike"},
        {"sku": "SNK-005", "category": "sneakers", "colour": "blue", "size": "8", "price": 1650, "brand": "adidas"},
        {"sku": "SNK-006", "category": "sneakers", "colour": "red", "size": "9", "price": 2300, "brand": "puma"},
        {"sku": "SNK-007", "category": "sneakers", "colour": "grey", "size": "8", "price": 1400, "brand": "reebok"},
        {"sku": "SNK-008", "category": "sneakers", "colour": "green", "size": "10", "price": 1800, "brand": "adidas"},

        # Formal shoes
        {"sku": "FRM-001", "category": "formal shoes", "colour": "black", "size": "9", "price": 2600, "brand": "zara"},
        {"sku": "FRM-002", "category": "formal shoes", "colour": "brown", "size": "9", "price": 2400, "brand": "zara"},
        {"sku": "FRM-003", "category": "formal shoes", "colour": "black", "size": "8", "price": 1950, "brand": "hm"},
        {"sku": "FRM-004", "category": "formal shoes", "colour": "brown", "size": "10", "price": 2900, "brand": "zara"},

        # Formal shirts
        {"sku": "FSH-001", "category": "formal shirt", "colour": "white", "size": "m", "price": 1200, "brand": "uniqlo"},
        {"sku": "FSH-002", "category": "formal shirt", "colour": "blue", "size": "l", "price": 1350, "brand": "uniqlo"},
        {"sku": "FSH-003", "category": "formal shirt", "colour": "black", "size": "m", "price": 1450, "brand": "zara"},
        {"sku": "FSH-004", "category": "formal shirt", "colour": "white", "size": "l", "price": 1800, "brand": "zara"},
        {"sku": "FSH-005", "category": "formal shirt", "colour": "grey", "size": "s", "price": 950, "brand": "hm"},

        # Casual shirts
        {"sku": "CSH-001", "category": "casual shirt", "colour": "blue", "size": "m", "price": 1100, "brand": "levis"},
        {"sku": "CSH-002", "category": "casual shirt", "colour": "green", "size": "l", "price": 1250, "brand": "uniqlo"},
        {"sku": "CSH-003", "category": "casual shirt", "colour": "white", "size": "m", "price": 1050, "brand": "hm"},
        {"sku": "CSH-004", "category": "casual shirt", "colour": "red", "size": "xl", "price": 1400, "brand": "levis"},
        {"sku": "CSH-005", "category": "casual shirt", "colour": "black", "size": "m", "price": 1300, "brand": "zara"},

        # T-shirts
        {"sku": "TSH-001", "category": "t-shirt", "colour": "black", "size": "m", "price": 650, "brand": "nike"},
        {"sku": "TSH-002", "category": "t-shirt", "colour": "white", "size": "l", "price": 700, "brand": "adidas"},
        {"sku": "TSH-003", "category": "t-shirt", "colour": "blue", "size": "m", "price": 550, "brand": "puma"},
        {"sku": "TSH-004", "category": "t-shirt", "colour": "red", "size": "s", "price": 500, "brand": "hm"},
        {"sku": "TSH-005", "category": "t-shirt", "colour": "yellow", "size": "l", "price": 600, "brand": "uniqlo"},
        {"sku": "TSH-006", "category": "t-shirt", "colour": "green", "size": "xl", "price": 750, "brand": "nike"},

        # Jeans
        {"sku": "JNS-001", "category": "jeans", "colour": "blue", "size": "m", "price": 2200, "brand": "levis"},
        {"sku": "JNS-002", "category": "jeans", "colour": "black", "size": "l", "price": 2400, "brand": "levis"},
        {"sku": "JNS-003", "category": "jeans", "colour": "blue", "size": "l", "price": 1700, "brand": "hm"},
        {"sku": "JNS-004", "category": "jeans", "colour": "grey", "size": "m", "price": 1950, "brand": "zara"},

        # Chinos
        {"sku": "CHN-001", "category": "chinos", "colour": "brown", "size": "m", "price": 1600, "brand": "uniqlo"},
        {"sku": "CHN-002", "category": "chinos", "colour": "blue", "size": "l", "price": 1750, "brand": "zara"},
        {"sku": "CHN-003", "category": "chinos", "colour": "green", "size": "m", "price": 1450, "brand": "hm"},

        # Hoodies
        {"sku": "HOD-001", "category": "hoodie", "colour": "black", "size": "l", "price": 1900, "brand": "nike"},
        {"sku": "HOD-002", "category": "hoodie", "colour": "grey", "size": "m", "price": 1750, "brand": "adidas"},
        {"sku": "HOD-003", "category": "hoodie", "colour": "blue", "size": "xl", "price": 1600, "brand": "puma"},
        {"sku": "HOD-004", "category": "hoodie", "colour": "green", "size": "l", "price": 1500, "brand": "uniqlo"},

        # Jackets
        {"sku": "JKT-001", "category": "jacket", "colour": "black", "size": "l", "price": 3400, "brand": "nike"},
        {"sku": "JKT-002", "category": "jacket", "colour": "green", "size": "m", "price": 2900, "brand": "wildcraft"},
        {"sku": "JKT-003", "category": "jacket", "colour": "blue", "size": "xl", "price": 3100, "brand": "adidas"},
        {"sku": "JKT-004", "category": "jacket", "colour": "brown", "size": "l", "price": 3800, "brand": "zara"},

        # Backpacks
        {"sku": "BAG-001", "category": "backpack", "colour": "black", "size": "one-size", "price": 1400, "brand": "wildcraft"},
        {"sku": "BAG-002", "category": "backpack", "colour": "blue", "size": "one-size", "price": 1650, "brand": "nike"},
        {"sku": "BAG-003", "category": "backpack", "colour": "grey", "size": "one-size", "price": 1250, "brand": "puma"},
        {"sku": "BAG-004", "category": "backpack", "colour": "green", "size": "one-size", "price": 1850, "brand": "wildcraft"},

        # Smartwatches
        {"sku": "WTC-001", "category": "smartwatch", "colour": "black", "size": "one-size", "price": 4500, "brand": "garmin"},
        {"sku": "WTC-002", "category": "smartwatch", "colour": "grey", "size": "one-size", "price": 3200, "brand": "casio"},
        {"sku": "WTC-003", "category": "smartwatch", "colour": "blue", "size": "one-size", "price": 3900, "brand": "garmin"},
    ]

    with catalogue_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["sku", "category", "colour", "size", "price", "brand"])
        writer.writeheader()
        writer.writerows(products)

    requests: list[dict[str, object]] = [
        # Standard progressive requests
        {
            "request_id": "SYN-001",
            "query": "black running shoes size nine under two thousand from nike please",
            "target_sku": "SHO-001",
            "filters": {"category": "running shoes", "colour": "black", "size": "9", "budget_max": 2000, "brand": "nike"},
        },
        {
            "request_id": "SYN-002",
            "query": "nike black running shoes size 9 between 2000 and 2600 for marathon training",
            "target_sku": "SHO-002",
            "filters": {"category": "running shoes", "colour": "black", "size": "9", "budget_min": 2000, "budget_max": 2600, "brand": "nike"},
        },
        {
            "request_id": "SYN-003",
            "query": "black running shoes size eight under 1800 from nike for daily jogging",
            "target_sku": "SHO-003",
            "filters": {"category": "running shoes", "colour": "black", "size": "8", "budget_max": 1800, "brand": "nike"},
        },
        {
            "request_id": "SYN-004",
            "query": "adidas black running shoes size ten under 2k for gym workouts",
            "target_sku": "SHO-004",
            "filters": {"category": "running shoes", "colour": "black", "size": "10", "budget_max": 2000, "brand": "adidas"},
        },
        {
            "request_id": "SYN-005",
            "query": "white running shoes size nine under 2000 by nike with good grip",
            "target_sku": "SHO-005",
            "filters": {"category": "running shoes", "colour": "white", "size": "9", "budget_max": 2000, "brand": "nike"},
        },
        {
            "request_id": "SYN-006",
            "query": "adidas white running shoes size nine under 2500 for morning runs",
            "target_sku": "SHO-006",
            "filters": {"category": "running shoes", "colour": "white", "size": "9", "budget_max": 2500, "brand": "adidas"},
        },
        {
            "request_id": "SYN-007",
            "query": "blue running shoes size nine under 1700 from puma lightweight mesh",
            "target_sku": "SHO-007",
            "filters": {"category": "running shoes", "colour": "blue", "size": "9", "budget_max": 1700, "brand": "puma"},
        },
        {
            "request_id": "SYN-008",
            "query": "asics blue running shoes size 10 under 3000 with cushioned sole",
            "target_sku": "SHO-008",
            "filters": {"category": "running shoes", "colour": "blue", "size": "10", "budget_max": 3000, "brand": "asics"},
        },
        {
            "request_id": "SYN-009",
            "query": "red running shoes size 8 under 1500 from puma for track practice",
            "target_sku": "SHO-009",
            "filters": {"category": "running shoes", "colour": "red", "size": "8", "budget_max": 1500, "brand": "puma"},
        },
        {
            "request_id": "SYN-010",
            "query": "grey asics running shoes size nine under 3500 for long distance",
            "target_sku": "SHO-010",
            "filters": {"category": "running shoes", "colour": "grey", "size": "9", "budget_max": 3500, "brand": "asics"},
        },
        # Mid-request corrections (FR-13)
        {
            "request_id": "SYN-011",
            "query": "black running shoes no wait white running shoes size nine under 2000 from nike",
            "target_sku": "SHO-005",
            "filters": {"category": "running shoes", "colour": "white", "size": "9", "budget_max": 2000, "brand": "nike"},
        },
        {
            "request_id": "SYN-012",
            "query": "nike sneakers scratch that adidas white sneakers size nine under two thousand",
            "target_sku": "SNK-002",
            "filters": {"category": "sneakers", "colour": "white", "size": "9", "budget_max": 2000, "brand": "adidas"},
        },
        {
            "request_id": "SYN-013",
            "query": "formal shirt actually make it casual shirt in blue size medium from levis under 1200",
            "target_sku": "CSH-001",
            "filters": {"category": "casual shirt", "colour": "blue", "size": "m", "budget_max": 1200, "brand": "levis"},
        },
        {
            "request_id": "SYN-014",
            "query": "not running shoes formal shoes in black size nine from zara under 2700",
            "target_sku": "FRM-001",
            "filters": {"category": "formal shoes", "colour": "black", "size": "9", "budget_max": 2700, "brand": "zara"},
        },
        {
            "request_id": "SYN-015",
            "query": "white sneakers size nine from nike instead make that black sneakers from puma under 1800",
            "target_sku": "SNK-003",
            "filters": {"category": "sneakers", "colour": "black", "size": "9", "budget_max": 1800, "brand": "puma"},
        },
        # Late constraints (FR-14)
        {
            "request_id": "SYN-016",
            "query": "nike black running shoes size nine between 2200 and 2500",
            "target_sku": "SHO-002",
            "filters": {"category": "running shoes", "colour": "black", "size": "9", "budget_min": 2200, "budget_max": 2500, "brand": "nike"},
        },
        {
            "request_id": "SYN-017",
            "query": "zara formal shirt in white size large under 1900 for office meetings",
            "target_sku": "FSH-004",
            "filters": {"category": "formal shirt", "colour": "white", "size": "l", "budget_max": 1900, "brand": "zara"},
        },
        {
            "request_id": "SYN-018",
            "query": "uniqlo white formal shirt size medium under 1300 crisp cotton",
            "target_sku": "FSH-001",
            "filters": {"category": "formal shirt", "colour": "white", "size": "m", "budget_max": 1300, "brand": "uniqlo"},
        },
        {
            "request_id": "SYN-019",
            "query": "uniqlo blue formal shirt size large under 1500 for work",
            "target_sku": "FSH-002",
            "filters": {"category": "formal shirt", "colour": "blue", "size": "l", "budget_max": 1500, "brand": "uniqlo"},
        },
        {
            "request_id": "SYN-020",
            "query": "zara black formal shirt size medium under 1500 slim fit",
            "target_sku": "FSH-003",
            "filters": {"category": "formal shirt", "colour": "black", "size": "m", "budget_max": 1500, "brand": "zara"},
        },
        # Other categories, typo/tri-gram resilience & code-mixed aliases
        {
            "request_id": "SYN-021",
            "query": "black tshirt size medium from nike under 700 cotton",
            "target_sku": "TSH-001",
            "filters": {"category": "t-shirt", "colour": "black", "size": "m", "budget_max": 700, "brand": "nike"},
        },
        {
            "request_id": "SYN-022",
            "query": "white t shirt size large from addidas under 800 breathable",
            "target_sku": "TSH-002",
            "filters": {"category": "t-shirt", "colour": "white", "size": "l", "budget_max": 800, "brand": "adidas"},
        },
        {
            "request_id": "SYN-023",
            "query": "blue tee size medium by puma under 600 for summer",
            "target_sku": "TSH-003",
            "filters": {"category": "t-shirt", "colour": "blue", "size": "m", "budget_max": 600, "brand": "puma"},
        },
        {
            "request_id": "SYN-024",
            "query": "levis blue jeans size medium under 2300 classic straight fit",
            "target_sku": "JNS-001",
            "filters": {"category": "jeans", "colour": "blue", "size": "m", "budget_max": 2300, "brand": "levis"},
        },
        {
            "request_id": "SYN-025",
            "query": "levis black denim size large under 2500 regular fit",
            "target_sku": "JNS-002",
            "filters": {"category": "jeans", "colour": "black", "size": "l", "budget_max": 2500, "brand": "levis"},
        },
        {
            "request_id": "SYN-026",
            "query": "hm blue jeans size large under 1800 relaxed style",
            "target_sku": "JNS-003",
            "filters": {"category": "jeans", "colour": "blue", "size": "l", "budget_max": 1800, "brand": "hm"},
        },
        {
            "request_id": "SYN-027",
            "query": "zara grey jeans size medium under 2000 comfort stretch",
            "target_sku": "JNS-004",
            "filters": {"category": "jeans", "colour": "grey", "size": "m", "budget_max": 2000, "brand": "zara"},
        },
        {
            "request_id": "SYN-028",
            "query": "uniqlo brown chinos size medium under 1700 office casual",
            "target_sku": "CHN-001",
            "filters": {"category": "chinos", "colour": "brown", "size": "m", "budget_max": 1700, "brand": "uniqlo"},
        },
        {
            "request_id": "SYN-029",
            "query": "zara blue chinos size large under 1800 tailored fit",
            "target_sku": "CHN-002",
            "filters": {"category": "chinos", "colour": "blue", "size": "l", "budget_max": 1800, "brand": "zara"},
        },
        {
            "request_id": "SYN-030",
            "query": "hm green chinos size medium under 1500 everyday wear",
            "target_sku": "CHN-003",
            "filters": {"category": "chinos", "colour": "green", "size": "m", "budget_max": 1500, "brand": "hm"},
        },
        {
            "request_id": "SYN-031",
            "query": "nike black hoodie size large under 2000 fleece pullover",
            "target_sku": "HOD-001",
            "filters": {"category": "hoodie", "colour": "black", "size": "l", "budget_max": 2000, "brand": "nike"},
        },
        {
            "request_id": "SYN-032",
            "query": "adidas grey sweatshirt size medium under 1800 warm cotton",
            "target_sku": "HOD-002",
            "filters": {"category": "hoodie", "colour": "grey", "size": "m", "budget_max": 1800, "brand": "adidas"},
        },
        {
            "request_id": "SYN-033",
            "query": "puma blue hoodie size xl under 1700 winter training",
            "target_sku": "HOD-003",
            "filters": {"category": "hoodie", "colour": "blue", "size": "xl", "budget_max": 1700, "brand": "puma"},
        },
        {
            "request_id": "SYN-034",
            "query": "uniqlo green hoodie size large under 1600 soft zip style",
            "target_sku": "HOD-004",
            "filters": {"category": "hoodie", "colour": "green", "size": "l", "budget_max": 1600, "brand": "uniqlo"},
        },
        {
            "request_id": "SYN-035",
            "query": "nike black jacket size large under 3500 windproof outer",
            "target_sku": "JKT-001",
            "filters": {"category": "jacket", "colour": "black", "size": "l", "budget_max": 3500, "brand": "nike"},
        },
        {
            "request_id": "SYN-036",
            "query": "wildcraft green jacket size medium under 3000 outdoor trekking",
            "target_sku": "JKT-002",
            "filters": {"category": "jacket", "colour": "green", "size": "m", "budget_max": 3000, "brand": "wildcraft"},
        },
        {
            "request_id": "SYN-037",
            "query": "wildcraft black backpack one size under 1500 for college laptop",
            "target_sku": "BAG-001",
            "filters": {"category": "backpack", "colour": "black", "size": "one-size", "budget_max": 1500, "brand": "wildcraft"},
        },
        {
            "request_id": "SYN-038",
            "query": "nike blue backpack free size under 1700 for gym gear",
            "target_sku": "BAG-002",
            "filters": {"category": "backpack", "colour": "blue", "size": "one-size", "budget_max": 1700, "brand": "nike"},
        },
        {
            "request_id": "SYN-039",
            "query": "garmin black smartwatch one size under 4600 with gps tracker",
            "target_sku": "WTC-001",
            "filters": {"category": "smartwatch", "colour": "black", "size": "one-size", "budget_max": 4600, "brand": "garmin"},
        },
        {
            "request_id": "SYN-040",
            "query": "casio grey smartwatch one size under 3500 digital display",
            "target_sku": "WTC-002",
            "filters": {"category": "smartwatch", "colour": "grey", "size": "one-size", "budget_max": 3500, "brand": "casio"},
        },
    ]

    with dev_path.open("w", encoding="utf-8") as f:
        for req in requests:
            f.write(json.dumps(req) + "\n")

    return catalogue_path, dev_path


if __name__ == "__main__":
    generate_synthetic_fixtures(Path(__file__).parent)
