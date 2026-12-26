# Lett' uce Eat — Production Backend REST API

A production-ready **Django 5.2 & Django REST Framework** backend powering the **Lett' uce Eat** online food ordering and collaborative split-bill dining platform.

Built as an **Apps-Based Modular Monolith**, the system combines JWT/Google authentication, catalog discovery, cart management, Razorpay checkout, an atomic multi-diner Split Bill engine with double-entry ledger accounting, Celery/Redis background maintenance jobs, and containerized Gunicorn deployment.

---

## Table of Contents

1. [System Architecture & Tech Stack](#1-system-architecture--tech-stack)
2. [Repository Structure](#2-repository-structure)
3. [Domain Modules & Workflows](#3-domain-modules--workflows)
4. [API Endpoint Reference (48 Endpoints)](#4-api-endpoint-reference-48-endpoints)
5. [Environment Configuration](#5-environment-configuration)
6. [Local Development Setup](#6-local-development-setup)
7. [Docker & Production Deployment](#7-docker--production-deployment)
8. [Background Tasks & Maintenance](#8-background-tasks--maintenance)
9. [Testing Strategy](#9-testing-strategy)
10. [API Testing & QA Documentation (Hoppscotch)](#10-api-testing--qa-documentation-hoppscotch)
11. [Production Hardening Checklist](#11-production-hardening-checklist)

---

## 1. System Architecture & Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Core Framework** | Python 3.13, Django `5.2.5`, DRF `3.16.1` | Modular monolith REST API |
| **Authentication** | `djangorestframework-simplejwt` `5.5.1`, `django-allauth` `65.12.0`, `dj-rest-auth` `7.0.1` | JWT Bearer auth (24h access / 15d sliding refresh) + Google OAuth2 |
| **Database** | PostgreSQL (`psycopg2-binary` `2.9.13`) / SQLite3 via `DATABASE_URL` | Relational persistence with `@transaction.atomic` and `select_for_update()` row locking |
| **Payments** | `razorpay` `2.0.0` | Order creation, HMAC SHA-256 signature verification, refunds, and webhook reconciliation |
| **Async & Scheduling** | Celery `5.7.0`, Redis `8.2.0`, `django-celery-beat` `2.9.0`, `django-celery-results` `2.6.0` | Background expiry, claim release, stuck finalization recovery, and refund retries |
| **WSGI & Containers** | Gunicorn `27.0.1`, Docker, Docker Compose | Multi-worker production HTTP server & multi-service orchestration |
| **Media & Email** | Pillow `11.3.0`, Django SMTP Backend | Image uploads (`menu_items/`, `profile_pics/`) and transactional email notifications |

---

## 2. Repository Structure

```text
Lett-_Uce_Eat-API-shubham/
├── apps/
│   ├── accounts/                  # CustomUser, JWT login/refresh, registration, Google OAuth, emails
│   ├── menu/                      # MenuItem & Badge catalog, search, filters, sorting, soft-delete CRUD
│   ├── cart/                      # Authenticated shopping cart, quantity updates, soft-delete & clear
│   ├── orders/                    # Single-payer checkout, Razorpay flow, active/past order pipelines
│   ├── split_bill/                # Collaborative bill splitting, QR passes, reservations, ledger, refunds
│   │   ├── models.py              # State machine models, transitions & domain exceptions
│   │   ├── services.py            # Session lifecycle, allocations, invitations, order finalization
│   │   ├── reservations.py        # Atomic inventory locking & 15-minute reservation holds
│   │   ├── payments.py            # Pessimistic slot claiming, idempotency, Razorpay & webhook HMAC
│   │   ├── refunds.py             # Refund processing, retries & restaurant settlement reconciliation
│   │   ├── qr.py                  # Cryptographic QR token generation & public resolution
│   │   └── tasks.py               # Celery / cron maintenance tasks
│   └── contact/                   # Public customer inquiry submission & authenticated review/management
├── common/                        # Shared exceptions, pagination, permissions, responses, utils, validators
├── config/                        # Settings (django-environ), root URLConf, Celery, WSGI & ASGI
├── docker/
│   ├── entrypoint.sh              # Runs migrations & collectstatic before container boot
│   └── start.sh                   # Starts Gunicorn with configurable workers, threads & timeouts
├── scripts/
│   └── run_maintenance.py         # Standalone CLI runner for Split Bill maintenance jobs
├── api-testing-documentation/     # Hoppscotch collection, environment, test payloads & PDF manual
├── Dockerfile                     # Python 3.13-slim production image
├── docker-compose.yml             # web, redis, celery_worker, and celery_beat services
├── manage.py
├── requirements.txt               # Full pinned dependency lock
├── .env.example                   # Environment variable template
├── .gitignore
└── .dockerignore
```

---

## 3. Domain Modules & Workflows

### `apps.accounts` — Identity & Authentication
- Extends `AbstractUser` with `CustomUser` (`phone` validated via `PHONE_REGEX_VALIDATOR`, address fields, `profile_picture`, `is_deleted` soft-delete metadata).
- Dispatches dual SMTP notifications (welcome email to user + alert to `ADMIN_EMAIL`) on registration and Google OAuth sign-in.

### `apps.menu` — Catalog & Discovery
- `MenuItem` and `Badge` models with automatic unique `slug` generation and `is_deleted` soft-deletion.
- Supports live search (`Q` lookups across `name`, `cuisine`, `diet_type`), multi-value `cuisine` and `diettype` filters, budget ceiling (`goal` `0–100000`), and price sorting (`price_asc`, `price_desc`).

### `apps.cart` & `apps.orders` — Single-Payer Checkout
- Atomic cart creation/increment (`add_or_update_cart_item`), subtotal calculation, and soft-deletion (`PUT` endpoints).
- `/api/order/create/` creates `PENDING` orders and initializes a Razorpay order (falling back to `order_demo_*` in `DEBUG` mode when keys are unconfigured).
- `/api/order/confirm/` verifies payment signatures, transitions orders to `CONFIRMED`, clears active cart items, and emails itemized receipts to the user and `ADMIN_EMAIL`.

### `apps.split_bill` — Collaborative Multi-Diner Engine
- **Equal & Custom Splits**: Supports `2–4` participants with exact paise-level remainder distribution (`calculate_equal_allocations`).
- **State Machine**: Enforces strict transitions across `DRAFT` → `LOCKED` → `RESERVATION_PENDING` → `READY_FOR_PAYMENT` → `COLLECTING` → `PARTIALLY_PAID` → `FULLY_PAID` → `FINALIZING` → `COMPLETED` (plus `EXPIRED`, `CANCELLED`, `REFUND_PENDING`, `REFUNDED`, `FAILED`).
- **Concurrency & Idempotency**: Uses `select_for_update()` to prevent double-claiming contribution slots (`claim_contribution_slot`), enforces idempotency keys on `SplitPayment`, and blocks overpayments via `calculate_ledger_confirmed_total()`.
- **Immutable Ledger & Settlement**: Every collection and refund appends an auditable `SplitPaymentLedger` entry; full payment triggers order creation (`OrderStatus.CONFIRMED`) and `RestaurantSettlement` reconciliation.
- **Webhook Verification**: `/api/split-bill/webhook/razorpay/` verifies `X-Razorpay-Signature` via HMAC SHA-256 and deduplicates events via `SplitWebhookEvent`.

---

## 4. API Endpoint Reference (48 Endpoints)

All endpoints are mounted under `/api/` (plus Django Admin at `/admin/`).

<details>
<summary><strong>Accounts (4 endpoints)</strong></summary>

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/register/` | Public | Register a new `CustomUser` & send welcome/admin emails |
| `POST` | `/api/token/` | Public | Obtain SimpleJWT `access` & `refresh` token pair |
| `POST` | `/api/token/refresh/` | Public | Refresh an access token using a valid refresh token |
| `POST` | `/api/auth/google/` | Public | Verify Google ID token and issue JWT pair + user profile |

</details>

<details>
<summary><strong>Menu (9 URL routes / 7 views)</strong></summary>

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/hero_page/` | Public | Latest 3 available dishes + distinct cuisines (`?search=`) |
| `GET` | `/api/menu_card/` | Public | Filter & sort menu (`?search=&cuisine=&diettype=&goal=&sort=`) |
| `GET` | `/api/dish_details/<slug>/` | Public | Single dish details with badges |
| `GET` | `/api/menu_item/` | JWT | Paginated active menu items (`?limit=&offset=`) |
| `POST` | `/api/menu_item/create/` | Public* | Create menu item (multipart image + fields) |
| `PUT` | `/api/menu_item/update/<int:pk>/` | Public* | Partial update of menu item by primary key |
| `PUT` | `/api/menu_item/update/<slug:slug>/` | Public* | Partial update of menu item by slug |
| `PUT` | `/api/menu_item/delete/<int:pk>/` | Public* | Soft-delete menu item by primary key |
| `PUT` | `/api/menu_item/delete/<slug:slug>/` | Public* | Soft-delete menu item by slug |

</details>

<details>
<summary><strong>Cart & Orders (8 endpoints)</strong></summary>

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/dish_details/<slug>/add_to_cart/` | JWT | Add item or increment quantity (`{"quantity": int}`) |
| `GET` | `/api/cart/` | JWT | List active cart items & `total_cart_price` |
| `PUT` | `/api/cart/delete/<slug>/` | JWT | Soft-delete cart item by `MenuItem` slug |
| `POST` | `/api/cart/clear/` | JWT | Soft-delete all active cart items for current user |
| `POST` | `/api/order/create/` | JWT | Create `PENDING` orders from cart & init Razorpay order |
| `POST` | `/api/order/confirm/` | JWT | Verify Razorpay payment, confirm orders & clear cart |
| `GET` | `/api/order/` | JWT | Paginated active orders (`confirmed`, `out_for_delivery`) |
| `GET` | `/api/past_order/` | JWT | Delivered past orders |

</details>

<details>
<summary><strong>Split Bill (23 endpoints)</strong></summary>

| Method | Endpoint | Auth / Permission | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/split-bill/session/create/` | JWT | Create `DRAFT` split session (`EQUAL` or `CUSTOM`, `2–4` slots) |
| `GET` | `/api/split-bill/session/<uuid:session_id>/` | JWT + Participant/Host | Retrieve session, slots, reservation & QR URL |
| `PUT` | `/api/split-bill/session/<uuid:session_id>/allocations/` | JWT + Host | Update allocations while in `DRAFT` |
| `POST` | `/api/split-bill/session/<uuid:session_id>/lock/` | JWT + Host | Lock allocations (`DRAFT` → `LOCKED`) |
| `POST` | `/api/split-bill/session/<uuid:session_id>/cancel/` | JWT + Host | Cancel session (auto-refunds if paid) |
| `GET` | `/api/split-bill/session/<uuid:session_id>/progress/` | Public | Real-time payment progress & slot count |
| `POST` | `/api/split-bill/session/<uuid:session_id>/invite/` | JWT + Host | Generate invitation token for a slot |
| `POST` | `/api/split-bill/invitation/join/` | JWT | Join session via `invite_token` |
| `GET` | `/api/split-bill/session/<uuid:session_id>/contributions/` | JWT + Participant/Host | List slot allocations & claim state |
| `GET` | `/api/split-bill/qr/<str:qr_token>/` | Public | Resolve QR token to live session & slot status |
| `POST` | `/api/split-bill/session/<uuid:session_id>/reserve/` | JWT + Host | Lock cart prices & hold restaurant reservation |
| `GET` | `/api/split-bill/session/<uuid:session_id>/reservation/` | JWT + Participant/Host | Retrieve reservation status & expiry |
| `POST` | `/api/split-bill/session/<uuid:session_id>/reservation/release/` | JWT + Host | Release active reservation |
| `POST` | `/api/split-bill/payment/initiate/` | JWT | Claim slot & create Razorpay order |
| `POST` | `/api/split-bill/payment/confirm/` | JWT | Verify slot payment, append ledger & finalize if paid |
| `GET` | `/api/split-bill/payment/<uuid:payment_id>/status/` | JWT | Retrieve individual `SplitPayment` status |
| `POST` | `/api/split-bill/webhook/razorpay/` | Public (HMAC) | Process Razorpay `payment.captured` / `order.paid` webhooks |
| `GET` | `/api/split-bill/session/<uuid:session_id>/history/` | JWT + Participant/Host | Payment attempts & immutable ledger entries |
| `GET` | `/api/split-bill/session/<uuid:session_id>/finalization/` | JWT + Participant/Host | Check order finalization status |
| `GET` | `/api/split-bill/session/<uuid:session_id>/orders/` | JWT + Participant/Host | Retrieve finalized orders for session |
| `GET` | `/api/split-bill/refund/<uuid:refund_id>/status/` | JWT | Retrieve single `SplitRefund` status |
| `GET` | `/api/split-bill/session/<uuid:session_id>/refunds/` | JWT + Participant/Host | List refunds for session |
| `GET` | `/api/split-bill/session/<uuid:session_id>/settlement/` | JWT + Host | Retrieve `RestaurantSettlement` reconciliation |

</details>

<details>
<summary><strong>Contact & Support (4 endpoints)</strong></summary>

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/contact/` | JWT | Paginated list of non-deleted contact inquiries |
| `POST` | `/api/contact/create/` | Public | Submit contact / order cancellation inquiry |
| `PUT` | `/api/contact/update/<int:pk>/` | Public* | Partial update of contact record |
| `PUT` | `/api/contact/delete/<int:pk>/` | Public* | Soft-delete contact record |

</details>

*\*Marked `AllowAny` in the current implementation; review [Section 11](#11-production-hardening-checklist) before exposing publicly.*

---

## 5. Environment Configuration

Copy [.env.example](.env.example) to `.env` and populate values appropriate for your environment (never commit `.env` to Git):

| Variable | Purpose | Production Notes |
| :--- | :--- | :--- |
| `SECRET_KEY` | Django cryptographic signing key | Generate a unique 50+ character random string |
| `DEBUG` | Debug mode toggle (`True`/`False`) | **Must be `False`** in production |
| `ALLOWED_HOSTS` | Comma-separated allowed hostnames | Set your exact API domain(s), e.g., `api.example.com` |
| `DATABASE_URL` | `django-environ` DB connection string | Use managed PostgreSQL (e.g., Neon/RDS) in production; defaults to `sqlite:///db.sqlite3` |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Google OAuth2 credentials | Required for `/api/auth/google/` |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `ADMIN_EMAIL` | SMTP credentials & admin alert email | Use an SMTP app password or transactional email relay |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Razorpay gateway & webhook HMAC secrets | Required for live/test Razorpay verification |
| `SPLIT_BILL_SESSION_TIMEOUT_MINUTES`, `SPLIT_BILL_RESERVATION_TIMEOUT_MINUTES`, `SPLIT_BILL_PAYMENT_CLAIM_TIMEOUT_MINUTES` | Split Bill hold durations | Defaults: `30`, `15`, `10` minutes |
| `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` | Redis URLs for Celery | Defaults: `redis://localhost:6379/0` (`redis://redis:6379/0` in Docker Compose) |

---

## 6. Local Development Setup

```bash
# 1. Create and activate virtual environment
python -m venv env
env\Scripts\activate          # Windows
# source env/bin/activate     # Linux / macOS

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
cp .env.example .env

# 4. Apply migrations and create admin user
python manage.py migrate
python manage.py createsuperuser

# 5. Start development server
python manage.py runserver
```

API base URL: `http://127.0.0.1:8000/api/`

---

## 7. Docker & Production Deployment

The repository includes a multi-container [docker-compose.yml](docker-compose.yml) and [Dockerfile](Dockerfile) (`python:3.13-slim`) running four services:
- **`web`**: Gunicorn (`config.wsgi:application`) via [docker/start.sh](docker/start.sh) (`GUNICORN_WORKERS=3`, `GUNICORN_THREADS=2`, `GUNICORN_TIMEOUT=120`) on port `8000`.
- **`redis`**: Redis 7 Alpine broker and result backend.
- **`celery_worker`**: Asynchronous task worker (`celery -A config.celery worker --loglevel=info`).
- **`celery_beat`**: Periodic task scheduler (`celery -A config.celery beat --loglevel=info`).

### Build & Run with Docker Compose

```bash
# Ensure .env is configured for your environment
docker compose up --build -d

# Run database migrations inside the web container
docker compose exec web python manage.py migrate --noinput
docker compose exec web python manage.py createsuperuser
```

### Standalone Gunicorn Deployment (PaaS / VM)

```bash
pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput
gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --threads 2 --timeout 120
```

> **Note**: In Docker Compose, update `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND` in `.env` to `redis://redis:6379/0` so worker containers resolve the Compose `redis` service hostname.

---

## 8. Background Tasks & Maintenance

`apps/split_bill/tasks.py` provides idempotent maintenance jobs to keep sessions, reservations, and refunds consistent:
- `expire_stale_sessions`: Expires timed-out sessions or initiates automatic refunds for partially paid sessions.
- `expire_stale_reservations`: Marks expired `CONFIRMED` reservations as `EXPIRED`.
- `release_expired_contribution_claims`: Unlocks timed-out slot claims when payment was not completed.
- `reconcile_stuck_finalizations`: Recovers sessions stuck in `FULLY_PAID` or `FINALIZING`.
- `retry_failed_refunds`: Retries pending/failed Razorpay refunds.

Run all maintenance tasks manually or via cron using:
```bash
python scripts/run_maintenance.py
```

---

## 9. Testing Strategy

Unit, model, serializer, service, permission, background-task, and API integration tests live directly inside each app's `tests.py` and `common/tests.py` (`90` total tests):

```bash
# Run the full test suite
python manage.py test

# Run tests individually by module
python manage.py test apps.accounts
python manage.py test apps.menu
python manage.py test apps.cart
python manage.py test apps.orders
python manage.py test apps.contact
python manage.py test apps.split_bill
python manage.py test common
```

> **Tip**: During tests (`'test' in sys.argv`), `config/settings.py` automatically switches `PASSWORD_HASHERS` to `MD5PasswordHasher` for fast execution. If `DATABASE_URL` points to a remote PostgreSQL instance, test database creation/teardown requires database `CREATEDB` permissions and no lingering external connections during `DROP DATABASE`.

---

## 10. API Testing & QA Documentation (Hoppscotch)

Ready-to-import QA artifacts for manual verification across all 48 endpoints are located in `api-testing-documentation/`:
- `API_TESTING_DOCUMENTATION.pdf` — Complete manual QA guide with testing sequence, schemas, error cases, and sign-off checklist.
- `hoppscotch_collection.json` — Importable Hoppscotch v2 collection grouped by module.
- `hoppscotch_environment.json` — Environment variables (`BASE_URL`, `ACCESS_TOKEN`, `SESSION_ID`, etc.).
- `API_TEST_DATA.json` — Reusable valid, negative, and edge-case payloads.

---

## 11. Production Hardening Checklist

Before going live with public traffic, address the following items flagged by `python manage.py check --deploy` and code inspection:

1. **Environment Secrets**: Set `DEBUG=False`, a high-entropy `SECRET_KEY`, and explicit hostnames in `ALLOWED_HOSTS` (avoid `*`).
2. **HTTPS & Cookie Security**: Place the API behind an SSL-terminating reverse proxy (Nginx / Cloudflare / PaaS load balancer) and configure `SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS`, `SESSION_COOKIE_SECURE`, and `CSRF_COOKIE_SECURE` in [config/settings.py](config/settings.py).
3. **CORS Origins**: Replace `CORS_ALLOW_ALL_ORIGINS = True` in [config/settings.py](config/settings.py) with `CORS_ALLOWED_ORIGINS` restricted to your trusted frontend domain(s).
4. **Admin Endpoint Permissions**: `MenuItemCreateAPI`, `MenuItemUpdateAPI`, `MenuItemDeleteAPI` ([apps/menu/views.py](apps/menu/views.py)) and `ContactUpdateAPI`, `ContactDeleteAPI` ([apps/contact/views.py](apps/contact/views.py)) currently use `AllowAny`. Restrict these to `IsAdminUser` if only staff should mutate catalog or support records.
5. **Media Storage**: Local `media/` storage is ephemeral in containerized environments; configure object storage (e.g., S3 / Cloudinary) or persistent volumes (`media_volume` in `docker-compose.yml`).
