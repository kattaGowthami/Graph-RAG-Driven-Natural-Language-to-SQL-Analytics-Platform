"""Generate a synthetic, internally consistent supply chain dataset as CSV files.

Tables: suppliers, products, warehouses, customers, inventory, invoices, invoice_lines, shipments.
Patterns are built in on purpose (seasonality, growth, a late carrier, a stockout-prone warehouse,
overdue invoices) so the insight agent has something real to find.

Usage:  uv run python scripts/generate_data.py [--out ../data] [--seed 42]
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

from faker import Faker

START_DATE = date(2024, 1, 1)
END_DATE = date(2026, 11, 30)
AS_OF = date(2026, 12, 13)  # "today" for payment status
TAX_RATE = 0.08

N_SUPPLIERS = 60
N_PRODUCTS = 400
N_CUSTOMERS = 500
BASE_INVOICES_PER_DAY = 12

CATEGORIES: dict[str, list[str]] = {
    "Electronics": ["Laptops", "Mobile Phones", "Accessories", "Audio"],
    "Home & Kitchen": ["Cookware", "Appliances", "Furniture", "Storage"],
    "Industrial Supplies": ["Tools", "Safety Equipment", "Fasteners", "Packaging"],
    "Apparel": ["Menswear", "Womenswear", "Footwear", "Workwear"],
    "Food & Beverage": ["Snacks", "Beverages", "Pantry Staples"],
    "Health & Personal Care": ["Skincare", "Supplements", "Hygiene"],
    "Automotive": ["Spare Parts", "Lubricants", "Car Care"],
}
PRICE_RANGE = {
    "Electronics": (15, 1800),
    "Home & Kitchen": (8, 900),
    "Industrial Supplies": (2, 400),
    "Apparel": (6, 220),
    "Food & Beverage": (1, 40),
    "Health & Personal Care": (3, 90),
    "Automotive": (4, 600),
}
ADJECTIVES = ["Pro", "Ultra", "Classic", "Eco", "Max", "Prime", "Lite", "Smart", "Heavy-Duty", "Essential"]

REGIONS = {
    "Northeast": [("New York", "NY"), ("Boston", "MA"), ("Philadelphia", "PA"), ("Newark", "NJ")],
    "Southeast": [("Atlanta", "GA"), ("Miami", "FL"), ("Charlotte", "NC"), ("Nashville", "TN")],
    "Midwest": [("Chicago", "IL"), ("Columbus", "OH"), ("Detroit", "MI"), ("Minneapolis", "MN")],
    "Southwest": [("Dallas", "TX"), ("Houston", "TX"), ("Phoenix", "AZ"), ("Denver", "CO")],
    "West": [("Los Angeles", "CA"), ("San Francisco", "CA"), ("Seattle", "WA"), ("Portland", "OR")],
}
WAREHOUSE_SITES = [
    ("Newark", "NJ", "Northeast"), ("Boston", "MA", "Northeast"),
    ("Atlanta", "GA", "Southeast"), ("Miami", "FL", "Southeast"),
    ("Chicago", "IL", "Midwest"), ("Columbus", "OH", "Midwest"),
    ("Dallas", "TX", "Southwest"), ("Phoenix", "AZ", "Southwest"),
    ("Denver", "CO", "Southwest"), ("Los Angeles", "CA", "West"),
    ("Seattle", "WA", "West"), ("Oakland", "CA", "West"),
]
STOCKOUT_PRONE_WAREHOUSE = 8  # Phoenix

SUPPLIER_COUNTRIES = ["USA", "USA", "USA", "China", "China", "India", "India", "Germany", "Mexico",
                      "Vietnam", "Japan", "South Korea", "Canada"]
PAYMENT_TERMS = ["NET15", "NET30", "NET30", "NET45", "NET60"]
SEGMENTS = {"Retail": 0.40, "Wholesale": 0.25, "Enterprise": 0.15, "Online": 0.20}
SEGMENT_LINES = {"Retail": (1, 3), "Wholesale": (3, 8), "Enterprise": (4, 10), "Online": (1, 2)}
SEGMENT_QTY = {"Retail": (1, 5), "Wholesale": (10, 80), "Enterprise": (20, 150), "Online": (1, 3)}
PAYMENT_METHODS = ["Bank Transfer", "Credit Card", "ACH", "Check", "Credit Card"]

# carrier: (on-time probability, avg delay days when late, cost per kg)
CARRIERS = {
    "SwiftFreight": (0.93, 2, 1.10),
    "OceanLink Logistics": (0.88, 4, 0.55),
    "RapidRoute": (0.71, 3, 0.80),  # the unreliable one
    "PrimeHaul": (0.90, 2, 0.95),
    "SkyCargo Express": (0.95, 1, 2.40),
}
MODES = {"Ground": (3, 6), "Express": (1, 2), "Air": (1, 3), "Sea": (12, 25)}
MODE_WEIGHTS = {"Ground": 0.55, "Express": 0.2, "Air": 0.15, "Sea": 0.10}
MONTH_SEASONALITY = {1: 0.80, 2: 0.82, 3: 0.95, 4: 0.97, 5: 1.0, 6: 1.0,
                     7: 0.95, 8: 1.02, 9: 1.05, 10: 1.12, 11: 1.40, 12: 1.55}
YEARLY_GROWTH = 0.12


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"  {path.name:<20} {len(rows):>7,} rows")


def gen_suppliers(fake: Faker, rng: random.Random) -> list[dict]:
    rows = []
    for i in range(1, N_SUPPLIERS + 1):
        country = rng.choice(SUPPLIER_COUNTRIES)
        domestic = country in ("USA", "Canada", "Mexico")
        name = fake.unique.company()
        rows.append({
            "supplier_id": i,
            "supplier_name": name,
            "country": country,
            "city": fake.city(),
            "contact_email": f"sales@{name.split()[0].lower().strip(',')}{i}.example.com",
            "rating": round(rng.triangular(2.5, 5.0, 4.1), 1),
            "lead_time_days": rng.randint(3, 14) if domestic else rng.randint(18, 55),
            "payment_terms": rng.choice(PAYMENT_TERMS),
            "is_active": rng.random() > 0.08,
            "onboarded_date": fake.date_between(date(2018, 1, 1), date(2025, 6, 30)).isoformat(),
        })
    return rows


def gen_products(fake: Faker, rng: random.Random, suppliers: list[dict]) -> list[dict]:
    brands = [fake.unique.last_name() + suffix for suffix in rng.choices(["", " Co", " Labs", " Works"], k=45)]
    rows = []
    for i in range(1, N_PRODUCTS + 1):
        category = rng.choice(list(CATEGORIES))
        sub = rng.choice(CATEGORIES[category])
        lo, hi = PRICE_RANGE[category]
        price = round(rng.uniform(lo, hi) * rng.choice([1, 1, 1, 0.6]), 2)
        margin = rng.uniform(0.12, 0.55)
        brand = rng.choice(brands)
        rows.append({
            "product_id": i,
            "sku": f"{category[:3].upper()}-{sub[:3].upper()}-{i:05d}",
            "product_name": f"{brand} {rng.choice(ADJECTIVES)} {sub.rstrip('s')} {rng.randint(100, 999)}",
            "category": category,
            "sub_category": sub,
            "brand": brand,
            "supplier_id": rng.randint(1, len(suppliers)),
            "unit_cost": round(price * (1 - margin), 2),
            "unit_price": price,
            "weight_kg": round(rng.uniform(0.1, 3.0) if category not in ("Home & Kitchen", "Automotive")
                               else rng.uniform(0.5, 25.0), 2),
            "reorder_level": rng.choice([20, 30, 50, 75, 100]),
            "is_active": rng.random() > 0.05,
            "launched_date": fake.date_between(date(2019, 1, 1), date(2025, 12, 31)).isoformat(),
        })
    return rows


def gen_warehouses(fake: Faker, rng: random.Random) -> list[dict]:
    rows = []
    for i, (city, state, region) in enumerate(WAREHOUSE_SITES, start=1):
        rows.append({
            "warehouse_id": i,
            "warehouse_name": f"{city} Distribution Center",
            "city": city,
            "state": state,
            "country": "USA",
            "region": region,
            "capacity_units": rng.choice([40_000, 60_000, 80_000, 120_000, 150_000]),
            "manager_name": fake.name(),
            "opened_date": fake.date_between(date(2012, 1, 1), date(2022, 12, 31)).isoformat(),
        })
    return rows


def gen_customers(fake: Faker, rng: random.Random) -> list[dict]:
    rows = []
    seg_names, seg_w = list(SEGMENTS), list(SEGMENTS.values())
    for i in range(1, N_CUSTOMERS + 1):
        segment = rng.choices(seg_names, seg_w)[0]
        region = rng.choice(list(REGIONS))
        city, state = rng.choice(REGIONS[region])
        name = fake.name() if segment in ("Retail", "Online") else fake.unique.company()
        rows.append({
            "customer_id": i,
            "customer_name": name,
            "segment": segment,
            "city": city,
            "state": state,
            "country": "USA",
            "region": region,
            "email": f"customer{i}@example.com",
            "credit_limit": {"Retail": 5_000, "Online": 3_000, "Wholesale": 50_000,
                             "Enterprise": 250_000}[segment] * rng.choice([1, 1, 2]),
            "created_date": fake.date_between(date(2020, 1, 1), date(2025, 10, 31)).isoformat(),
        })
    return rows


def nearest_warehouse(region: str, warehouses: list[dict], rng: random.Random) -> int:
    local = [w["warehouse_id"] for w in warehouses if w["region"] == region]
    return rng.choice(local) if rng.random() < 0.85 else rng.choice(warehouses)["warehouse_id"]


def gen_sales(rng: random.Random, products: list[dict], customers: list[dict], warehouses: list[dict]):
    invoices, lines, shipments = [], [], []
    active_products = [p for p in products if p["is_active"]]
    # popularity skew: a few products sell a lot more
    popularity = [rng.paretovariate(1.3) for _ in active_products]
    carriers = list(CARRIERS)
    carrier_w = [0.25, 0.15, 0.22, 0.23, 0.15]
    modes, mode_w = list(MODES), list(MODE_WEIGHTS.values())
    inv_id = line_id = ship_id = 0

    for day in daterange(START_DATE, END_DATE):
        growth = (1 + YEARLY_GROWTH) ** ((day - START_DATE).days / 365)
        weekday = 0.6 if day.weekday() >= 5 else 1.0
        expected = BASE_INVOICES_PER_DAY * MONTH_SEASONALITY[day.month] * growth * weekday
        n_today = max(0, int(rng.gauss(expected, expected ** 0.5)))

        for _ in range(n_today):
            inv_id += 1
            cust = rng.choice(customers)
            seg = cust["segment"]
            wh = nearest_warehouse(cust["region"], warehouses, rng)
            n_lines = rng.randint(*SEGMENT_LINES[seg])
            chosen = rng.choices(active_products, popularity, k=n_lines)
            subtotal = discount_total = weight = 0.0
            seen = set()
            for p in chosen:
                if p["product_id"] in seen:
                    continue
                seen.add(p["product_id"])
                line_id += 1
                qty = rng.randint(*SEGMENT_QTY[seg])
                disc = rng.choice([0, 0, 0, 0.05, 0.10]) if seg in ("Retail", "Online") else \
                    rng.choice([0.05, 0.10, 0.15, 0.20])
                if day.month == 11 and day.day >= 20:  # Black Friday promos
                    disc = max(disc, 0.15)
                gross = qty * p["unit_price"]
                line_total = round(gross * (1 - disc), 2)
                subtotal += line_total
                discount_total += gross - line_total
                weight += qty * p["weight_kg"]
                lines.append({
                    "line_id": line_id,
                    "invoice_id": inv_id,
                    "product_id": p["product_id"],
                    "quantity": qty,
                    "unit_price": p["unit_price"],
                    "discount_pct": disc,
                    "line_total": line_total,
                })

            subtotal = round(subtotal, 2)
            tax = round(subtotal * TAX_RATE, 2)
            total = round(subtotal + tax, 2)
            terms = {"Retail": 0, "Online": 0, "Wholesale": 30, "Enterprise": 45}[seg]
            due = day + timedelta(days=terms)

            # payment behaviour
            if rng.random() < 0.025:
                status, paid_amount, paid_date = "Cancelled", 0.0, None
            elif seg in ("Retail", "Online"):
                status, paid_amount, paid_date = "Paid", total, day
            else:
                pay_delay = int(rng.gauss(terms, 12)) + (10 if seg == "Enterprise" and rng.random() < 0.3 else 0)
                pay_day = day + timedelta(days=max(0, pay_delay))
                if pay_day <= AS_OF and rng.random() > 0.04:
                    status, paid_amount, paid_date = "Paid", total, pay_day
                elif rng.random() < 0.2:
                    status, paid_amount, paid_date = "Partially Paid", round(total * rng.uniform(0.2, 0.8), 2), None
                else:
                    status, paid_amount, paid_date = ("Overdue" if due < AS_OF else "Unpaid"), 0.0, None
                if status == "Partially Paid" and due >= AS_OF:
                    status = "Unpaid" if paid_amount == 0 else status

            invoices.append({
                "invoice_id": inv_id,
                "invoice_number": f"INV-{day.year}-{inv_id:07d}",
                "customer_id": cust["customer_id"],
                "warehouse_id": wh,
                "invoice_date": day.isoformat(),
                "due_date": due.isoformat(),
                "status": status,
                "payment_method": rng.choice(PAYMENT_METHODS),
                "currency": "USD",
                "subtotal": subtotal,
                "discount_amount": round(discount_total, 2),
                "tax_amount": tax,
                "total_amount": total,
                "paid_amount": paid_amount,
                "paid_date": paid_date.isoformat() if paid_date else "",
            })

            if status == "Cancelled":
                continue
            ship_id += 1
            carrier = rng.choices(carriers, carrier_w)[0]
            mode = rng.choices(modes, mode_w)[0]
            on_time_p, delay_avg, cost_per_kg = CARRIERS[carrier]
            if day.month in (11, 12):
                on_time_p -= 0.07  # peak-season congestion
            ship_date = day + timedelta(days=rng.choice([0, 0, 1, 1, 2, 3]))
            promised = ship_date + timedelta(days=rng.randint(*MODES[mode]))
            late = rng.random() > on_time_p
            delivered = promised + timedelta(days=max(1, int(rng.expovariate(1 / delay_avg)))) if late else \
                promised - timedelta(days=rng.choice([0, 0, 0, 1]))
            if ship_date > AS_OF:
                s_status, delivered_str = "Pending", ""
            elif delivered > AS_OF:
                s_status, delivered_str = ("Delayed" if promised < AS_OF else "In Transit"), ""
            else:
                s_status = "Returned" if rng.random() < 0.02 else "Delivered"
                delivered_str = delivered.isoformat()
            mode_mult = {"Ground": 1.0, "Express": 1.8, "Air": 3.0, "Sea": 0.45}[mode]
            shipments.append({
                "shipment_id": ship_id,
                "invoice_id": inv_id,
                "warehouse_id": wh,
                "carrier": carrier,
                "shipping_mode": mode,
                "ship_date": ship_date.isoformat(),
                "promised_date": promised.isoformat(),
                "delivered_date": delivered_str,
                "status": s_status,
                "freight_cost": round(max(8.0, weight * cost_per_kg * mode_mult + rng.uniform(5, 25)), 2),
                "distance_km": rng.randint(30, 1200) if wh_region_match(cust, wh, warehouses) else
                rng.randint(1200, 4500),
            })
    return invoices, lines, shipments


def wh_region_match(cust: dict, wh_id: int, warehouses: list[dict]) -> bool:
    return warehouses[wh_id - 1]["region"] == cust["region"]


def gen_inventory(rng: random.Random, products: list[dict], warehouses: list[dict]) -> list[dict]:
    rows, inv_id = [], 0
    snapshot = date(2026, 12, 1)
    for w in warehouses:
        for p in products:
            if rng.random() > 0.6:
                continue
            inv_id += 1
            reorder_point = p["reorder_level"]
            safety = int(reorder_point * 0.5)
            stockout_p = 0.30 if w["warehouse_id"] == STOCKOUT_PRONE_WAREHOUSE else 0.04
            if rng.random() < stockout_p:
                on_hand = 0
            elif rng.random() < 0.15:
                on_hand = rng.randint(1, reorder_point)  # below reorder point
            else:
                on_hand = rng.randint(reorder_point, reorder_point * 12)
            reserved = min(on_hand, int(on_hand * rng.uniform(0, 0.3)))
            rows.append({
                "inventory_id": inv_id,
                "product_id": p["product_id"],
                "warehouse_id": w["warehouse_id"],
                "quantity_on_hand": on_hand,
                "quantity_reserved": reserved,
                "reorder_point": reorder_point,
                "safety_stock": safety,
                "last_restock_date": (snapshot - timedelta(days=rng.randint(1, 120))).isoformat(),
                "snapshot_date": snapshot.isoformat(),
            })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "data")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    fake = Faker("en_US")
    Faker.seed(args.seed)
    args.out.mkdir(parents=True, exist_ok=True)

    print(f"Generating synthetic supply chain data into {args.out} (seed={args.seed})")
    suppliers = gen_suppliers(fake, rng)
    products = gen_products(fake, rng, suppliers)
    warehouses = gen_warehouses(fake, rng)
    customers = gen_customers(fake, rng)
    inventory = gen_inventory(rng, products, warehouses)
    invoices, lines, shipments = gen_sales(rng, products, customers, warehouses)

    for name, rows in [("suppliers", suppliers), ("products", products), ("warehouses", warehouses),
                       ("customers", customers), ("inventory", inventory), ("invoices", invoices),
                       ("invoice_lines", lines), ("shipments", shipments)]:
        write_csv(args.out / f"{name}.csv", rows)
    print("Done.")


if __name__ == "__main__":
    main()
