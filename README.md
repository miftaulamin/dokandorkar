# Dokandorkar — E-commerce SaaS

One-click storefront SaaS for non-technical ecommerce owners (Bangladesh-first, COD).

Monorepo. Each app deploys independently; shared code lives in `packages/`.

## Apps

| App | Owner | What |
|---|---|---|
| `apps/api` | Miftaul | **FastAPI + PostgreSQL backend** (SQLAlchemy, Alembic, psycopg). Products CRUD, uploads, serves the dashboard on the same origin. |
| `apps/storefront` | Anik | Customer-facing shop — **3 template themes** (Makeup, Gadget, Groceries). One codebase, theme switched by config. The live shop a merchant's customers see. |
| `apps/merchant-dashboard` | Miftaul | Shop-owner admin panel (HTML/CSS/JS prototype, now wired to `apps/api`). |
| `apps/platform-admin` | — (TBD) | Internal SaaS operator panel: stores, subscriptions, support, system health. You-only. |
| `apps/marketing` | Anik | Public marketing site: pricing, features, blog. |
| `apps/mobile` | Sajid | Merchant panel mobile app (Capacitor shell of the dashboard). |
| `apps/payments` | Sajid | Payment integration service: per-store gateway adapters (SSLCommerz etc., merchant's own keys), webhooks, reconciliation. |

## Packages (shared)

| Package | What |
|---|---|
| `packages/ui` | Shared UI (buttons, cards, sidebar) — one source of truth |
| `packages/types` | Shared types: Product, Variant, Order, Store, ThemeConfig… |
| `packages/config` | Brand: color `#3B1EFF`, fonts (Bricolage Grotesque headings / Plus Jakarta Sans body) |

## Local development — API + dashboard

Prereqs: PostgreSQL running on `localhost:5432`, Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```powershell
# one-time: create role + databases (as the postgres superuser)
psql -U postgres -c "CREATE ROLE dokandar LOGIN PASSWORD 'your-password';"
psql -U postgres -c "CREATE DATABASE dokandar OWNER dokandar;"
# only needed to run the test suite:
psql -U postgres -c "CREATE DATABASE dokandar_test OWNER dokandar;"
psql -U postgres -d dokandar_test -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"

cd apps/api
Copy-Item .env.example .env        # then put the password into DATABASE_URL
uv sync                            # installs FastAPI, SQLAlchemy, Alembic, psycopg…
uv run alembic upgrade head        # create tables
uv run python scripts/seed.py         # 462 real Keshwood products (--reset to re-seed)
uv run python scripts/seed_orders.py  # 140 demo COD orders (--reset to re-seed)
uv run python scripts/seed_stock.py   # 18 demo stock movements (--reset to re-seed)
uv run uvicorn app.main:app --reload --port 8000
```

- Dashboard: **http://localhost:8000/** (Products, Categories, Orders, Order detail and Stock pages are backed by Postgres)
- APIs: `/api/products` (CRUD, bulk, status, uploads), `/api/categories` (list with product counts, add, rename, hide, reorder, delete with product move), `/api/orders` (list with tabs/counts/summary, detail, status, payment, delivery edit, internal note, line-item edit/add/remove, status event log) and `/api/stock` (stock list with available/hold tabs/counts/summary, add/remove/set adjust with reasons, per-product low-stock setting, movement history)
- Order detail page: **http://localhost:8000/#/orders/&lt;id&gt;** (or click any row in Orders)
- API docs (Swagger): **http://localhost:8000/docs**
- Tests: `cd apps/api && uv run pytest` (uses the `dokandar_test` database; the product form test also needs Node 22+ and Chrome, and is skipped without them)
- Service: `uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`
