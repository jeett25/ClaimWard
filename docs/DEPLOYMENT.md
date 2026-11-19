# FoodGuard — Deployment & Operations Manual

## 1. System Requirements

- **Operating System**: Linux (Ubuntu 22.04+ recommended), macOS, or Windows 10/11
- **Python**: 3.11.x (with local virtual environment `venv`)
- **Node.js**: v20.x or higher with `npm`
- **RAM**:
  - Minimum: 8 GB (for CPU inference)
  - Recommended: 16 GB+ for concurrent multi-model inference
- **Disk Storage**: 5 GB+ for model weights, virtual environment, and storage volume
- **GPU (Optional)**: NVIDIA GPU with CUDA 12.1+ support for hardware acceleration. PyTorch CPU inference is fully supported out of the box.

---

## 2. Local Development Setup

### Step 1: Initialize Virtual Environment
```bash
python -m venv venv
# On Windows:
.\venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate
```

### Step 2: Install Backend Packages
```bash
pip install -r requirements.txt
pip install fastapi "uvicorn[standard]" pydantic pydantic-settings "sqlalchemy>=2.0" alembic psycopg2-binary "passlib[argon2]" argon2-cffi PyJWT python-multipart httpx pytest pytest-asyncio
```

### Step 3: Run Database Seed Command
```bash
python scripts/seed_data.py --deterministic
```
This generates the normalized database schema, seeds the 10 demo accounts across all 4 roles with realistic menus and images, and creates `seed_credentials.md` locally.

### Step 4: Run Automated Tests
```bash
pytest -v
```
Verifies authentication, cross-role security, complete order lifecycle, mandatory camera dispatch & delivery evidence, real AI smoke inference, and all critical refund invariants.

### Step 5: Start Backend API Server
```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```
API documentation is available at `http://localhost:8000/api/docs`.

### Step 6: Start Next.js Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000` to access the portal.

---

## 3. Containerized Deployment (Docker Compose)

### Architecture
- `db`: PostgreSQL 16 image with persistent volume `foodguard_pgdata`
- `backend`: FastAPI with PyTorch & YOLOv11 models, mounted storage volume `./storage:/app/storage`
- `frontend`: Optimized Next.js 14 production build

### Starting Containers
```bash
docker compose up --build -d
```

### Service Health Checks
- Backend API Health: `curl http://localhost:8000/api/system/health`
- Multimodal AI Readiness: `curl http://localhost:8000/api/system/ai-readiness`

---

## 4. Operational Invariants & Limitations

1. **Camera Origin Assurance**:
   While the frontend enforces in-browser camera streaming (`navigator.mediaDevices.getUserMedia`) without a gallery selector for restaurant and courier roles, standard web browser sandboxes cannot cryptographically certify camera sensor origin. Server-side timestamping, SHA-256 hash logging, and audit logs are recorded for full chain-of-custody tracking.
2. **Payment Processing**:
   The MVP implements a simulated instant ledger. Real payment gateway webhooks (e.g., Stripe, Razorpay) are not connected; refunds are recorded with strict financial invariant caps in `refund_transactions`.
