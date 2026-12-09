from datetime import date
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from .settings import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Starter API for a multi-tenant retail management platform.",
)

origins = [item.strip() for item in settings.cors_origins.split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["http://localhost:8080"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["*"],
)

SAMPLE_PRODUCTS = [
    {"id": "prd-001", "name": "Cotton T-Shirt", "sku": "TSH-001", "category": "Apparel", "price": 499.0, "stock": 42},
    {"id": "prd-002", "name": "Everyday Backpack", "sku": "BAG-014", "category": "Accessories", "price": 899.0, "stock": 18},
    {"id": "prd-003", "name": "Steel Water Bottle", "sku": "BOT-008", "category": "Lifestyle", "price": 349.0, "stock": 7},
]
SAMPLE_BRANCHES = [
    {"id": "br-001", "name": "Main Store", "city": "Chennai", "status": "active"},
    {"id": "br-002", "name": "Anna Nagar", "city": "Chennai", "status": "active"},
]

@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "service": settings.app_name, "environment": settings.app_env}

@app.get("/api/v1/dashboard/summary", tags=["dashboard"])
def dashboard_summary():
    # Clearly marked sample metrics; replace with tenant-scoped SQL aggregates.
    return {
        "data_mode": "sample",
        "currency": "INR",
        "period": "This month",
        "gross_sales": 428650,
        "net_sales": 401280,
        "orders": 836,
        "units_sold": 1248,
        "average_order_value": 480,
        "low_stock_items": 12,
        "sales_change_percent": 12.8,
    }

@app.get("/api/v1/products", tags=["catalogue"])
def list_products(search: str | None = None):
    rows = SAMPLE_PRODUCTS
    if search:
        rows = [p for p in rows if search.lower() in p["name"].lower() or search.lower() in p["sku"].lower()]
    return {"data_mode": "sample", "items": rows, "total": len(rows)}

@app.get("/api/v1/branches", tags=["branches"])
def list_branches():
    return {"data_mode": "sample", "items": SAMPLE_BRANCHES, "total": len(SAMPLE_BRANCHES)}

@app.get("/api/v1/reports/sales", tags=["reports"])
def sales_report(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    branch_id: str | None = Query(default=None),
):
    if start_date and end_date and start_date > end_date:
        return {"error": "start_date must be on or before end_date"}
    # Sample response only. Real implementation must enforce the caller's tenant
    # and branch permissions in the database query, not trust a client-supplied ID.
    return {
        "data_mode": "sample",
        "filters": {"start_date": start_date, "end_date": end_date, "branch_id": branch_id},
        "totals": {"gross_sales": 428650, "discounts": 14370, "tax": 27100, "returns": 3000, "net_sales": 401280},
        "comparison": {"previous_period_net_sales": 356900, "change_percent": 12.4},
        "note": "Illustrative data. Replace with tenant- and permission-scoped transaction queries.",
    }

@app.get("/api/v1/system/database", tags=["system"])
def database_status():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"database": "connected"}
    except Exception:
        return {"database": "unavailable"}
