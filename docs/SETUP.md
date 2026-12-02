# Setting up FoodGuard on a new machine

Clone the repo, create a database, seed it, run two servers. About 20 minutes,
most of it waiting for `pip install` to pull PyTorch.

What the seed gives you: **10 users, 3 restaurants, 18 dishes** with their
ingredient mappings, and the application settings. It deliberately creates **no
orders, no complaints and no evidence photos** — you place orders yourself
through the UI, which is also how you get something to complain about.

---

## 0. What you need first

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.11 or 3.12 | 3.13 is untested; some wheels are not published for it yet |
| Node.js | 20 LTS | For the Next.js frontend |
| PostgreSQL | 14+ | Or use the Docker route in step 3 |
| git | any | |
| Disk | ~6 GB free | PyTorch and its CUDA wheels are most of it |

A GPU is **not** required. Everything runs on CPU; the models are small and a
complaint takes a few seconds instead of under one.

---

## 1. Clone and install

```bash
git clone https://github.com/jeett25/fraud-detection.git
cd fraud-detection

python -m venv venv
source venv/bin/activate          # Windows: .\venv\Scripts\activate

pip install -r requirements.txt   # this is the slow part, ~3-4 GB
```

The three trained YOLO models (`backend/ingredients_detect/best.pt`,
`spillage_detect/`, `foreign_object_detect/`) are **already in the repo**, about
19 MB each. You do not train or download anything.

DINOv2 is the exception: it is fetched from `torch.hub` (~350 MB) the first time
a package comparison runs, then cached in `~/.cache/torch/`. The first complaint
you file will therefore be slow. That is normal and happens once.

---

## 2. Configure

```bash
cp .env.example .env
```

Open `.env` and set:

- **`DATABASE_URL`** — see step 3.
- **`SECRET_KEY`** — generate your own, for local development too:

  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```

  `.env.example` ships this blank on purpose. It previously contained a real
  key, which meant everyone who followed these instructions ran the same
  key — one published in a public repository. That key is now rejected by
  value at startup, so a copy of it will not boot. Anything unset, shorter
  than 32 characters, or known-public fails fast with an explanation rather
  than signing sessions with something forgeable.
- **`GROQ_API_KEY`** — *optional*. Without it the chatbot falls back to a
  deterministic flow (buttons and pickers instead of free text). Every verdict,
  refund and score is identical either way: the LLM only classifies and
  phrases, it never decides. Get a free key at
  [console.groq.com](https://console.groq.com) if you want the conversational
  version.

The remaining three can stay at their defaults for local development:

- **`ENVIRONMENT`** — `development` locally. Setting it to `production` turns on
  startup checks that refuse an insecure cookie or a plain-HTTP CORS origin.
- **`COOKIE_SECURE`** — `false` locally. Local development is plain HTTP, and a
  secure cookie would never be sent at all, so login would appear to succeed and
  then every subsequent request would 401.
- **`CORS_ORIGINS`** — the defaults cover `localhost:3000`. The frontend itself
  does not depend on this (see below); it matters for direct API calls and
  `/api/docs`.

### The frontend talks to the backend through a server-side rewrite

`frontend/src/lib/api.ts` calls `/api/...` on its own origin, and
`frontend/next.config.js` forwards that to the backend from the **Next server**,
not from the browser. So there is no CORS preflight in normal use, and the
variable that matters when hosting is the rewrite target:

```bash
cp frontend/.env.example frontend/.env.local
```

`BACKEND_URL` defaults to `http://127.0.0.1:8000`, which is correct locally.
When the backend is hosted, point it at the deployed URL — otherwise the
frontend keeps proxying to localhost and every request fails, regardless of
what `CORS_ORIGINS` says.

---

## 3. Create the database

### Option A — local PostgreSQL

```bash
createdb foodguard
```

Then in `.env`:

```
DATABASE_URL=postgresql://localhost/foodguard
```

If your Postgres needs a user and password:

```
DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/foodguard
```

> Use `postgresql://`, not `postgresql+psycopg2://`. The app rewrites the URL to
> whichever driver is actually installed, and it normalises the `postgres://`
> form that hosting platforms hand out.

### Option B — Postgres in Docker

```bash
docker compose up -d db
```

Then in `.env`:

```
DATABASE_URL=postgresql://foodguard:foodguard_secure_password_2026@localhost:5432/foodguard
```

> **There is no SQLite option.** `DATABASE_URL` has no default, so the app
> refuses to start without one. That is deliberate: a SQLite fallback means a
> deployment with the variable unset starts *successfully* on a file on an
> ephemeral container disk, serves real orders and refunds, and loses all of it
> on the next restart — silently. Failing loudly at startup is better.
>
> The test suite does use SQLite, and sets `DATABASE_URL` itself
> (`tests/conftest.py`). That is why it runs in about 22 seconds with no
> database server, and it never touches a deployed code path.

---

## 3b. Create the schema

The application no longer creates tables when it starts. The schema belongs to
Alembic, so this is a step you run:

```bash
alembic upgrade head
```

That is the whole thing for a fresh, empty database. The URL comes from your
`.env` — `alembic.ini` deliberately has none, so migrations can never run
against a different database than the app.

> **If your database already has tables** — because you ran an older revision
> of this project, which created them at import time — do **not** run
> `upgrade`. Alembic would try to create tables that already exist and fail.
> Tell it the schema is already current instead:
>
> ```bash
> alembic stamp head
> ```
>
> That writes the revision into `alembic_version` without touching any table.
> Check which case you are in first:
>
> ```bash
> alembic current          # empty output = never migrated
> ```

Useful afterwards:

```bash
alembic current                 # the revision this database is on
alembic history --verbose       # every revision, newest first
alembic downgrade -1            # undo the last one
```

**Tests do not use migrations.** `tests/conftest.py` builds its throwaway
SQLite schema straight from the models, which is why the suite still runs in
about 22 seconds with no database server.

---

## 4. Seed it

```bash
python scripts/seed_data.py --deterministic
```

You should see:

```
Seeding Users and Roles...
Seeded 22 application settings.
Database seeded successfully!
Credentials written to seed_credentials.md
```

`--deterministic` gives everyone the fixed passwords in the table below. Drop
the flag and it generates random ones instead, writing them to
`seed_credentials.md` (git-ignored).

**The seed is a no-op if data already exists.** It prints *"Database already
contains seed data. Skipping re-seed."* and stops. To start over:

```bash
python scripts/seed_data.py --reset --deterministic
```

This drops every table and deletes stored evidence photos. It asks you to type
`reset` first. There is no migration tool in this project, so a schema change
means a rebuild — that is what `--reset` is for.

---

## 5. Run it

Two terminals.

**Backend** (from the repo root, venv active):

```bash
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

**Frontend:**

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:3000**.

The frontend proxies `/api/*` to `127.0.0.1:8000`, so both must be running.
API docs are at **http://localhost:8000/api/docs**.

---

## 6. Log in

| Role | Email | Password |
|---|---|---|
| Customer | `customer1@foodguard.local` | `CustomerOnePass!2026` |
| Restaurant | `olive@foodguard.local` | `OliveKitchenPass!2026` |
| Delivery | `delivery1@foodguard.local` | `DeliveryPass!2026_1111` |
| Admin | `admin@foodguard.local` | `AdminSecurePass!2026` |

All ten accounts and their passwords are in `seed_credentials.md` after seeding.
These are local demo accounts with fixed passwords — never deploy this seed
anywhere public.

---

## 7. Check it works

```bash
pytest -q
```

81 tests, about 25 seconds. They use their **own** SQLite database and storage
directory, so they never touch the data you just seeded. `GROQ_API_KEY` is
cleared inside the tests, so they never call the API or spend credits.

If `test_complaints_ai.py` hangs on the first run, that is DINOv2 downloading.

---

## 8. Getting to a complaint

The seed stops at dishes, so you have to drive one order through the system to
have anything to test against. The evidence chain is enforced at each step —
that is the point of the project, not an obstacle:

1. **Customer** → pick a restaurant → add dishes → place the order.
2. **Restaurant** → the order appears → *Mark Ready* requires a **dispatch
   photograph**. Photograph anything; a package is most realistic.
3. **Delivery** → accept → *Mark Delivered* requires a **delivery photograph**.
   Photograph the same object, so the package comparison has a real pair.
4. **Customer** → *Report a problem* on the delivered order → the chat opens.

Photo 2 is compared against photo 1, and your complaint photo against photo 2.
That chain is what attributes a tampered package to the courier rather than the
kitchen, so photographing three unrelated things makes the demo look broken when
it is actually working correctly.

---

## 9. Two settings to know about

Admin → **Settings**:

- **`dev_upload_enabled`** — ON by default. Lets you choose a file from disk
  instead of using the live camera, which is the only way to test with the
  sample images in `data/`. Turn it **OFF** before presenting.
- **`duplicate_detection_enabled`** — ON by default. Refuses a complaint photo
  that has been submitted before. Turn it **OFF** if you want to reuse the same
  sample image across several test scenarios, or your second one is refused as
  duplicate evidence.

Everything else (capture window, confidence thresholds, trust bands, fraud
weights, count tolerance) is editable there too, live, with no restart.

---

## 10. When something breaks

**`ModuleNotFoundError: psycopg2`** — SQLAlchemy chose the psycopg v3 driver.
Your `DATABASE_URL` should be a bare `postgresql://`; the app rewrites it. If
you forced `+psycopg`, remove that.

**`connection refused` on port 5432** — Postgres is not running.
`brew services start postgresql@16`, `sudo systemctl start postgresql`, or
`docker compose up -d db`.

**`relation "users" does not exist`** — the database exists but was never
seeded. Run step 4.

**`Database already contains seed data`** — expected. Use `--reset` if you
actually want a clean slate.

**The camera preview is black, or there is no camera prompt** — `getUserMedia`
needs a secure context. `http://localhost:3000` counts as one;
`http://192.168.x.x:3000` does not. Use localhost, or put it behind HTTPS.

**A complaint photo is refused before any model runs** — that is the quality
gate (blur, brightness, size), and it is working. It offers you a retake. The
thresholds are in Admin → Settings if your room is genuinely dark.

**Port 8000 or 3000 already in use** — `lsof -ti:8000 | xargs kill`.

---

## Where to read next

- `docs/COMPLAINT_SYSTEM_DESIGN.md` — every design decision and why, including
  the ones a reviewer is likely to attack.
- `docs/TEST_PLAN.md` — every scenario to run by hand, grouped A–G.
- `../README.md` — project overview and architecture.
