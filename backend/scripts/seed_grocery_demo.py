"""Idempotently seed grocery demo products and branch stock.

Run inside the API container after creating a fresh company and its first branch:
  python -m scripts.seed_grocery_demo --business-id <BUSINESS_UUID> --branch-id <BRANCH_UUID>

This only adds missing demo SKUs and inventory rows to the selected fresh company. It never deletes or overwrites records.
"""
import argparse
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Business, Branch, Product, BranchInventory

DEMO_PRODUCTS = [
    ("DEMO-GRC-001", "8901000000011", "Aashirvaad Atta 1 kg", "Staples", "https://images.unsplash.com/photo-1601050690597-df0568f70950?w=600&auto=format&fit=crop", "58.00", "0", "125", "20"),
    ("DEMO-GRC-002", "8901000000012", "India Gate Basmati Rice 1 kg", "Staples", "https://images.unsplash.com/photo-1586201375761-83865001e31c?w=600&auto=format&fit=crop", "110.00", "0", "64", "15"),
    ("DEMO-GRC-003", "8901000000013", "Toor Dal 1 kg", "Pulses & Dals", "https://images.unsplash.com/photo-1515543904379-3d757e2b0c8e?w=600&auto=format&fit=crop", "145.00", "0", "42", "12"),
    ("DEMO-GRC-004", "8901000000014", "Sunflower Oil 1 L", "Cooking Oil", "https://images.unsplash.com/photo-1474979266404-7eaacbcd87c5?w=600&auto=format&fit=crop", "145.00", "5", "38", "10"),
    ("DEMO-GRC-005", "8901000000015", "Tata Salt 1 kg", "Staples", "https://images.unsplash.com/photo-1518110925495-5fe2fda0442d?w=600&auto=format&fit=crop", "28.00", "0", "48", "15"),
    ("DEMO-GRC-006", "8901000000016", "Amul Toned Milk 500 ml", "Dairy", "https://images.unsplash.com/photo-1563636619-e9143da7973b?w=600&auto=format&fit=crop", "29.00", "0", "9", "20"),
    ("DEMO-GRC-007", "8901000000017", "Britannia Bread 400 g", "Bakery", "https://images.unsplash.com/photo-1509440159596-0249088772ff?w=600&auto=format&fit=crop", "45.00", "0", "7", "12"),
    ("DEMO-GRC-008", "8901000000018", "Maggi Noodles 70 g", "Snacks", "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?w=600&auto=format&fit=crop", "14.00", "5", "86", "25"),
    ("DEMO-GRC-009", "8901000000019", "Coca-Cola 750 ml", "Beverages", "https://images.unsplash.com/photo-1554866585-cd94860890b7?w=600&auto=format&fit=crop", "40.00", "28", "31", "12"),
    ("DEMO-GRC-010", "8901000000020", "Parle-G Biscuits 250 g", "Snacks", "https://images.unsplash.com/photo-1558961363-fa8fdf82db35?w=600&auto=format&fit=crop", "25.00", "0", "54", "15"),
    ("DEMO-GRC-011", "8901000000021", "Colgate Toothpaste 150 g", "Personal Care", "https://images.unsplash.com/photo-1609840114035-3c981b782dfe?w=600&auto=format&fit=crop", "98.00", "18", "18", "10"),
    ("DEMO-GRC-012", "8901000000022", "Surf Excel Detergent 1 kg", "Household", "https://images.unsplash.com/photo-1585421514738-01798e348b17?w=600&auto=format&fit=crop", "210.00", "18", "6", "10"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--business-id", required=True, type=UUID)
    parser.add_argument("--branch-id", required=True, type=UUID)
    args = parser.parse_args()

    with SessionLocal() as db:
        business = db.scalar(select(Business).where(
            Business.id == args.business_id, Business.archived_at.is_(None)
        ))
        if business is None:
            raise SystemExit("Active business ID was not found.")
        branch = db.scalar(select(Branch).where(
            Branch.id == args.branch_id,
            Branch.business_id == business.id,
            Branch.status == "active",
        ))
        if branch is None:
            raise SystemExit("Active branch ID was not found in the selected business.")

        created = 0
        stock_created = 0
        for sku, barcode, name, category, image_url, price, tax, qty, reorder in DEMO_PRODUCTS:
            product = db.scalar(select(Product).where(
                Product.business_id == business.id, Product.sku == sku
            ))
            if product is None:
                product = Product(
                    business_id=business.id, sku=sku, barcode=barcode, name=name,
                    category=category, description="Demo grocery product for testing.",
                    image_url=image_url, unit_price=Decimal(price), tax_rate=Decimal(tax),
                    active=True,
                )
                db.add(product)
                db.flush()
                created += 1
            inventory = db.scalar(select(BranchInventory).where(
                BranchInventory.business_id == business.id,
                BranchInventory.branch_id == branch.id,
                BranchInventory.product_id == product.id,
            ))
            if inventory is None:
                db.add(BranchInventory(
                    business_id=business.id, branch_id=branch.id, product_id=product.id,
                    quantity=Decimal(qty), reorder_level=Decimal(reorder),
                ))
                stock_created += 1
        db.commit()
        print(f"Business: {business.name}")
        print(f"Branch: {branch.name}")
        print(f"New demo products: {created}")
        print(f"New stock records: {stock_created}")
        print(f"Demo SKUs available: {len(DEMO_PRODUCTS)}")


if __name__ == "__main__":
    main()
