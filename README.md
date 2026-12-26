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

## Accounts, shops and the panel API

- One account (a person) can own several shops and switch between them. `POST /api/auth/signup`, `POST /api/auth/login` and the other `/api/auth/*` calls manage the account; the browser keeps an HttpOnly session cookie (`dk_session`, 30 days).
- Every panel request (`/api/products`, `/api/categories`, `/api/orders`, `/api/stock`, `/api/shop`, `/api/delivery`, `/api/uploads`, …) needs that cookie **and** an `X-Shop-Id: <id>` header naming a shop the account belongs to: a missing/malformed header gets 400, a shop the account is not a member of gets 403. Public routes are `/api/health`, the public `/api/auth/*` calls (`signup`, `login`, `logout`, `password-link/*`) and `/api/store/*`.
- Product slugs are unique per shop, so two shops can both have a product with the same name/slug.
- Seed data belongs to **shop 1** (`DEFAULT_MERCHANT_ID = 1`, slug `freshbazaar`). `seed.py`, `seed_orders.py` and `seed_stock.py` still write to that shop and create no account.
- To make the first owner of a shop, or to help someone who forgot their password, run the password-link script from `apps/api`:

```powershell
uv run python scripts/password_link.py --login 01712345678 --name "Shop Owner" --shop freshbazaar
uv run python scripts/password_link.py --login owner@example.com --shop freshbazaar --shop another-shop --base-url https://panel.example.com
```

  It creates the account without a password when it is missing, adds owner access to each `--shop` slug (nothing is changed if a slug does not exist), and prints one link like `http://localhost:8000/#/set-password/<token>` that is valid for 24 hours. Open the link in the panel to choose a password and log in.
