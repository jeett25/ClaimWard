# LY FoodGuard — Deployment-Ready Food Delivery & AI Complaint Verification Platform

FoodGuard is an end-to-end, multi-authority food delivery platform featuring real-time AI complaint verification and fraud decision support.

---

## Key Features

1. **Four Authorities & Strict Access Control**:
   - **Customer**: Browse restaurants, order food, track orders, file photographic complaints with camera capture, view transparent AI review findings.
   - **Restaurant**: Manage menus and INR pricing, accept and prepare incoming orders, mandatory in-browser camera photograph of packed food before dispatch.
   - **Delivery Partner**: Mobile-first interface, atomic order assignment, mandatory in-browser camera photograph of doorstep delivery.
   - **Administrator**: Comprehensive operations oversight, order inspection, AI prediction review, decision overrides with audit logs, and refund ledger enforcement.

2. **Multimodal AI Verification Architecture**:
   - **Ingredients Detector (`backend/ingredients_detect/best.pt`)**: YOLOv11s model trained on 104 food classes to detect missing items, unexpected toppings, and quantity shortages against ordered item lists.
   - **Spillage Detector (`backend/spillage_detect/best.pt`)**: YOLOv11s model classifying container spills and leakage.
   - **Foreign Object Detector (`backend/foreign_object_detect/best.pt`)**: YOLOv11s model detecting insects and foreign contaminants.
   - **Package Verifier (`backend/siamese/`)**: DINOv2 visual token matching comparing restaurant dispatch photo against customer complaint photo.

3. **Critical Financial Refund Invariants (Strictly Enforced)**:
   - **Rule A**: Maximum one full refund per order. Subsequent monetary refunds are permanently blocked.
   - **Rule B**: Cumulative refunds can never exceed original order refundable amount.
   - **Rule C**: Atomic database conditional updates prevent race conditions and double payouts.
   - **Rule D**: Admin manual overrides cannot bypass financial order ceilings.
   - **Rule E**: Explicit simulated refund ledger with idempotency deduplication.

---

## Tech Stack

- **Frontend**: Next.js 14 (App Router, TypeScript strict mode, Tailwind CSS)
- **Backend**: Python 3.11, FastAPI, Pydantic, SQLAlchemy 2.0, Passlib (Argon2id)
- **Database**: PostgreSQL / SQLite with foreign key constraints and transactional row locking
- **AI / Computer Vision**: PyTorch, Ultralytics YOLOv11, DINOv2 (ViT), OpenCV

---

## Quick Start Instructions

> Setting this up on a fresh machine? Follow **[docs/SETUP.md](docs/SETUP.md)**
> instead — it covers the database, the seed data, the evidence chain you need
> to walk through before a complaint can be filed, and what to do when something
> does not start. The steps below are the short version.

### 1. Setup Environment
```bash
python -m venv venv
# Windows:
.\venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 2. Seed Database
```bash
python scripts/seed_data.py --deterministic
```
This generates `seed_credentials.md` (git-ignored) with initial credentials for all 10 seed accounts across all 4 roles.

### 3. Run Automated Tests
```bash
pytest -v
```

### 4. Run Application
Backend:
```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend:
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`.

### 5. Alternative: Run via Docker Compose
```bash
docker compose up --build -d
```
Access frontend at `http://localhost:3000` and API docs at `http://localhost:8000/api/docs`.

For production deployment and operations details, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

---

## Seed Accounts (Quick-Fill Available on Login Page)

| Role | Account Name | Login Email | Initial Password | Portal Route |
| :--- | :--- | :--- | :--- | :--- |
| CUSTOMER | Customer One | customer1@foodguard.local | CustomerOnePass!2026 | `/customer` |
| RESTAURANT | Olive Kitchen | olive@foodguard.local | OliveKitchenPass!2026 | `/restaurant` |
| DELIVERY_PARTNER | Delivery Partner One | delivery1@foodguard.local | DeliveryPass!2026_1111 | `/delivery` |
| ADMIN | FoodGuard Administrator | admin@foodguard.local | AdminSecurePass!2026 | `/admin` |


streamlit run frontend/app.py 
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
