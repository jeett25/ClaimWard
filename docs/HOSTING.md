# ClaimWard — Hosting Runbook

Step-by-step, from nothing to a live HTTPS link. Every command says what to run,
where to run it, and what you should see.

**Target architecture** — one server, four containers, one origin:

```
internet ──443──▶ Caddy ──┬── /api/*  ──▶ backend   (FastAPI + 3×YOLOv11s + DINOv2)
                          └── /       ──▶ frontend  (Next.js 14)
                                             backend ──▶ db  (PostgreSQL 16)
```

Only Caddy publishes a port. `backend`, `frontend` and `db` exist solely on the
internal Docker network, so Postgres is never internet-facing.

**Why one box rather than split hosting.** The frontend calls a *same-origin*
`/api` path, so putting it on a different host than the backend means CORS,
cross-site cookie rules (`SameSite`), and a proxy body-size limit on every
photo upload. One origin removes all three. It also makes evidence storage a
real disk instead of an ephemeral container filesystem.

---

## 0. Before you start

| Need | Notes |
|---|---|
| AWS account with credit | Check **applicable services** includes Lightsail — see §1 |
| GitHub repo | `Jeett25/ClaimWard`, already present |
| A hostname | Free DuckDNS subdomain is fine — §3 |
| An SSH keypair | Created in §4; nothing pre-existing required |

---

## 1. Confirm the AWS credit covers this

**Where:** `https://console.aws.amazon.com/billing/home#/credits`

AWS credits only apply to the services AWS designated for that credit. Ordinary
promotional credits normally include Lightsail; **AWS Educate / AWS Academy
credits are often restricted to a named list.**

Check four things:

1. **Amount remaining** — expect ~$95
2. **Expiration date** — expect ~late March 2027
3. **Applicable services** — must say *All services* or include *Amazon Lightsail*
4. **Payment preferences** (left sidebar) — is a card attached?

**If Lightsail is NOT on the list**, use EC2 instead; everything else in this
document is unchanged except §2. A `t3.medium` (2 vCPU / 4 GB) is the
equivalent, at roughly $30/month once you add a 30 GB gp3 volume and an IPv4
address — more than Lightsail's $24 bundle, which already includes storage,
transfer and a static IP.

> **The card question matters.** When the credit runs out, an account *with* a
> card starts billing you; an account *without* one has the instance stopped.
> Either way the link dies silently unless you act. §9 covers this.

---

## 2. Create the server

> **Why EC2 and not Lightsail.** Lightsail would be cheaper — $24/month
> all-inclusive against roughly $39 for the equivalent EC2 — but a new AWS
> account cannot create a Lightsail plan above the smallest sizes:
> `CreateInstances[ap-south-1]` returns *"your account can not create an
> instance using this Lightsail plan size"*. Raising it needs a support case
> with an uncertain turnaround. EC2 has no such block, so it is what this
> deployment uses. If the limit is ever lifted, moving is a new box and a DNS
> change — the stack below is unchanged.

**Where:** https://ap-south-1.console.aws.amazon.com/ec2/home?region=ap-south-1#LaunchInstances:

| Field | Value |
|---|---|
| Name | `claimward` |
| AMI | **Ubuntu Server 26.04 LTS (HVM), SSD** — **64-bit (x86)**. 24.04 is equally fine; this deployment runs 26.04 (`resolute`). |
| Instance type | **`t3.small`** — 2 vCPU, 2 GiB |
| Key pair | create `claimward-key`, type **ED25519**, format **.pem** |
| Storage | **30 GiB**, **gp3** (the 8 GiB default will not hold the images) |

> **Check Docker publishes for whichever Ubuntu you pick**, before relying on
> §5 — the install there derives the suite from `$VERSION_CODENAME`, and a
> release Docker has not built for fails at `apt-get update` with a 404:
>
> ```bash
> curl -s https://download.docker.com/linux/ubuntu/dists/ | grep resolute
> ```
>
> `resolute` is 26.04, `noble` is 24.04; both are present.

> **The architecture must be 64-bit (x86), not Arm.** The images CI builds are
> `amd64`; an Arm instance cannot run them and the failure appears only when
> the container starts.

> **Why `t3.small` and not something larger.** A new AWS account is held to
> free-tier-eligible instance types, and `t3.medium` is not one of them. Of
> what is offered, `c7i-flex.large` has the 4 GiB we would prefer but costs
> ~$62/month, which spends a $95 credit in six weeks. `t3.small` is ~$16, so
> the same credit lasts about four months.
>
> 2 GiB is genuinely tight and only works because of a measurement, not a
> hope. With all four models warm the backend holds **1.371 GiB**, the
> frontend 71 MiB and Caddy ~20 MiB; Ubuntu and the Docker daemon take
> ~350 MiB. That totals ~1.81 GiB, which fits — but only with Postgres moved
> off the box (see §5a) and swap configured (§5). Running the database here
> too does not fit, and the way it fails is the OOM killer taking a process
> mid-request, which looks like a random application crash.

### Security group

Create `claimward-sg` with exactly three inbound rules:

| Type | Port | Source |
|---|---|---|
| SSH | 22 | **Anywhere-IPv4 `0.0.0.0/0`** |
| HTTP | 80 | 0.0.0.0/0 |
| HTTPS | 443 | 0.0.0.0/0 |

> **Why SSH is open to the internet, which looks wrong.** "My IP" is the
> obvious choice and it breaks the deployment: GitHub Actions connects from
> its own runners, whose addresses are dynamic and span thousands of ranges
> far beyond a security group's rule limit. Pinning SSH to your address means
> the pipeline fails at the deploy step, at the end of a twelve-minute run.
>
> It also breaks *you*, more quietly — consumer broadband rotates addresses,
> so the rule silently stops matching and SSH hangs rather than refusing.
>
> What actually protects port 22 here is that **there is no password to
> guess**: the Ubuntu AMI ships with `PasswordAuthentication no` and only the
> two keys in `authorized_keys` can authenticate. §5 verifies that rather
> than assuming it. An exposed port with key-only authentication is the
> normal posture for a CI-deployed host; an exposed port with passwords
> enabled is the thing to avoid.

**No rule for 5432.** Postgres is reachable only on the internal Docker
network; an internet-facing database is how they get ransomwared.

### The key file

It downloads exactly once:

```bash
mkdir -p ~/.ssh
mv ~/Downloads/claimward-key.pem ~/.ssh/
chmod 400 ~/.ssh/claimward-key.pem
```

### Elastic IP

**EC2 → Elastic IPs → Allocate** → then **Actions → Associate** → instance
`claimward`.

Without it the public IP changes on every stop/start, which breaks DNS and
invalidates the TLS certificate. It is free **while associated with a running
instance** — an allocated but idle Elastic IP is billed, so release it rather
than leaving it spare.

**Record the address.** Referred to below as `<SERVER_IP>`.

### Connect

```bash
ssh -i ~/.ssh/claimward-key.pem ubuntu@<SERVER_IP>
```

**Expected:** an `ubuntu@ip-...:~$` prompt. Answer `yes` to the fingerprint
prompt. If it hangs, the security group's SSH source is probably pinned to a
"My IP" that has since changed.

## 3. Point a hostname at it

Caddy needs a hostname to get a Let's Encrypt certificate; certificates are not
issued for bare IP addresses. And HTTPS is not optional here — `COOKIE_SECURE`
is enforced on a hosted deployment, so over plain HTTP **nobody can log in**,
and the live-camera capture needs a secure origin for `getUserMedia`.

**Free route — DuckDNS:**

1. Go to `https://www.duckdns.org`, sign in with GitHub
2. Create a subdomain, e.g. `claimward` → gives `claimward.duckdns.org`
3. Set **current ip** to `<SERVER_IP>` and press *update ip*

**Verify before going further** (on your Mac):

```bash
dig +short claimward.duckdns.org
```

**Expected:** your `<SERVER_IP>`, and nothing else. If this is empty, wait a
minute and retry — Caddy will fail to get a certificate if DNS is not resolving
yet, and Let's Encrypt rate-limits failures.

---

## 4. Create the deploy SSH key

GitHub Actions needs its own key — separate from the `.pem` you downloaded at
launch and from EC2 Instance Connect, so that revoking CI's access never locks
you out of your own server.

**On your Mac:**

```bash
ssh-keygen -t ed25519 -C "github-actions-claimward" -f ~/.ssh/claimward_deploy -N ""
```

**Expected:** two files, `~/.ssh/claimward_deploy` (private) and
`~/.ssh/claimward_deploy.pub` (public).

Now print the public key — you will paste it onto the server next:

```bash
cat ~/.ssh/claimward_deploy.pub
```

---

## 5. Prepare the server

**Everything in this section runs ON THE SERVER**, in that SSH session.

### Install Docker

```bash
sudo apt-get update && sudo apt-get upgrade -y

# Docker's official repository, not Ubuntu's `docker.io` package, which is
# older and ships no `docker compose` plugin.
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io \
                        docker-buildx-plugin docker-compose-plugin

# So you can run docker without sudo. CI relies on this too.
sudo usermod -aG docker ubuntu
```

**Log out and back in** for the group change to apply, then verify:

```bash
docker --version && docker compose version
```

**Expected:** two version lines, e.g. `Docker version 27.x` and
`Docker Compose version v2.x`. If you get *permission denied*, the re-login did
not happen.

### Add swap

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

**Expected:** the `Swap:` row shows `4.0Gi`.

> **Why, and why it is not a fudge.** On 2 GiB this is load-bearing, not a
> safety net. Loading four models is a transient spike well above steady
> state, and without swap the kernel's OOM killer ends a process during boot.
>
> What makes it work rather than thrash is *which* pages go out. PyTorch maps
> far more than it touches — initialisation code, unused kernels, CUDA stubs
> that will never run on a CPU build. Those are cold the moment warm-up ends,
> so the kernel evicts them and they are never paged back. The 1.371 GiB of
> weights and activations that inference actually touches stays resident.
>
> Set swappiness low so the kernel prefers evicting page cache over anonymous
> memory, and only spills under real pressure:
>
> ```bash
> echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swap.conf
> sudo sysctl -p /etc/sysctl.d/99-swap.conf
> ```

### Verify that passwords really are disabled

Port 22 is open to the internet (see §2), so this is the control that matters.
Do not skip it:

```bash
sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin|pubkeyauthentication|challengeresponseauthentication|kbdinteractiveauthentication)'
```

**Expected — all five, exactly:**

```
pubkeyauthentication yes
passwordauthentication no
kbdinteractiveauthentication no
permitrootlogin prohibit-password   # 'without-password' on OpenSSH < 8.7; same meaning
challengeresponseauthentication no
```

`sshd -T` prints the *effective* configuration after every include and
override, which is why it is used here instead of reading sshd_config: a
drop-in under /etc/ssh/sshd_config.d/ can re-enable passwords, and grepping
the main file would not show it.

If `passwordauthentication` comes back `yes`:

```bash
echo -e 'PasswordAuthentication no\nKbdInteractiveAuthentication no' \
  | sudo tee /etc/ssh/sshd_config.d/99-no-passwords.conf
sudo systemctl restart ssh
sudo sshd -T | grep ^passwordauthentication   # must now say no
```

### Install the deploy key

Still on the server, paste the **public** key you printed in §4:

```bash
echo "ssh-ed25519 AAAA...rest-of-your-public-key github-actions-claimward" \
  >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

### Create the application directory

```bash
sudo mkdir -p /opt/claimward
sudo chown ubuntu:ubuntu /opt/claimward
```

---

## 5a. Create the database (Neon)

**In a browser, not on the server.**

Postgres does not run on the instance. §2 explains why in numbers: the backend
holds 1.371 GiB with the models warm, and 2 GiB does not have room for a
database container on top of it.

Moving it off is not purely a concession. The database now **outlives the
instance** — which matters a great deal here, because this instance runs on
AWS credit with an expiry date (§9). When that runs out, the migration is a
new box and a DNS change; the orders, verdicts and audit trail do not move at
all.

1. **https://neon.tech** → **Sign up** (GitHub is fine; no card)
2. **Create a project**
   - **Name:** `claimward`
   - **Postgres version:** 16
   - **Region:** **AWS Asia Pacific (Singapore)** — the closest free region to
     Mumbai. Every query crosses the internet now rather than a Docker bridge,
     so the ~35 ms round trip is worth minimising.
3. On the project dashboard, find **Connection string**, and **turn the
   "Pooled connection" toggle ON**
4. Copy the whole string

It looks like this:

```
postgresql://neondb_owner:XXXXXXXX@ep-something-123-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
```

**Two things to verify before pasting it anywhere:**

- the host contains **`-pooler`**. The direct host caps connections well below
  what SQLAlchemy's 5 + 10 overflow pool opens during the model warm-up burst.
- it ends with **`?sslmode=require`**. Neon refuses plaintext, and dropping the
  parameter turns a working deployment into a connection error.

> **On Neon's scale-to-zero.** The free tier suspends the database after 5
> minutes idle, and the next query pays a second or two to wake it. This is
> safe here only because `backend/database/session.py` already sets
> `pool_pre_ping=True` — without it, SQLAlchemy would hand a request a socket
> Neon had closed underneath it. In practice the keep-alive in §10 means it is
> rarely cold anyway.

> **Free tier limits:** 0.5 GiB of storage and 190 compute-hours/month. This
> demo uses a few megabytes, and the 24-hour refresh keeps it that way.

---

## 6. Write the server's configuration

**On the server.** Generate the two secrets first — run each and keep the
output:

```bash
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))"
python3 -c "import secrets; print('METRICS_TOKEN=' + secrets.token_urlsafe(32))"
```

> Generate these **on the server, now**. Do not reuse a key from any
> documentation, this repository, or your local `.env`. Two previously
> committed keys are permanently blocklisted in `backend/core/config.py` and
> the app refuses to boot on them, precisely because a published signing key
> lets anyone mint an admin session.

Now create the file (`nano /opt/claimward/.env.prod`), using
`deploy/.env.prod.example` as the reference:

```bash
cat > /opt/claimward/.env.prod <<'EOF'
SITE_ADDRESS=claimward.duckdns.org
ACME_EMAIL=your-real-email@example.com
SECRET_KEY=<paste from above>
DATABASE_URL=<the Neon pooled string from §5a, ending in ?sslmode=require>
METRICS_TOKEN=<paste from above>
SENTRY_DSN=
GROQ_API_KEY=
GROQ_COST_PER_MTOK_IN=0
GROQ_COST_PER_MTOK_OUT=0
EOF

chmod 600 /opt/claimward/.env.prod
```

**`GROQ_API_KEY` is optional.** Get a free one at `https://console.groq.com` if
you want the natural-language complaint chat; without it the chat uses the
deterministic button flow and **every verdict, refund and trust score is
identical**. It changes how the conversation reads, not what the system decides.

---

## 7. Configure GitHub

### Secrets

**Where:** your repo → **Settings → Secrets and variables → Actions → Secrets →
New repository secret**

| Name | Value |
|---|---|
| `DEPLOY_HOST` | `<SERVER_IP>` |
| `DEPLOY_USER` | `ubuntu` |
| `DEPLOY_SSH_KEY` | Entire contents of `~/.ssh/claimward_deploy` — the **private** key, including the `-----BEGIN`/`-----END` lines |
| `DEPLOY_KNOWN_HOSTS` | See below |

Get the last one by running this **on your Mac**:

```bash
ssh-keyscan -t ed25519 <SERVER_IP>
```

**Expected:** one line starting with your IP and `ssh-ed25519`. Paste it whole.

> **Why pin the host key** rather than use `StrictHostKeyChecking=no`: without
> it, CI would accept *any* server answering on that IP, including an attacker
> who got there first, and hand over the deploy key.

### Variable

**Same page → Variables tab → New repository variable**

| Name | Value |
|---|---|
| `SITE_ADDRESS` | `claimward.duckdns.org` |

(A *variable*, not a secret — the smoke test needs to print it, and a hostname
is not confidential.)

### Environment

**Settings → Environments → New environment → name it `production`.**

Nothing else to configure. This scopes the deploy secrets and gives you a place
to later add a required approval before anything reaches the live link.

---

## 8. First deploy

### Bootstrap the stack manually, once

CI's deploy job expects `/opt/claimward` to already hold the compose file. For
the very first run, put it there yourself. **On the server:**

```bash
cd /opt/claimward
curl -fsSLO https://raw.githubusercontent.com/Jeett25/ClaimWard/main/deploy/docker-compose.prod.yml
curl -fsSLO https://raw.githubusercontent.com/Jeett25/ClaimWard/main/deploy/Caddyfile
ls -l
```

**Expected:** both files present. (After this, every deploy `scp`s the current
commit's versions over them, so the box always runs the configuration from the
commit that was tested.)

### Push, and let CI do the rest

**On your Mac:**

```bash
git add -A && git commit -m "Add CI/CD, fix the Docker build, and host the stack"
git push origin main
```

**Where to watch:** your repo → **Actions** tab.

**Expected sequence** (first run is the slowest — no caches yet):

| Job | Time | What it proves |
|---|---|---|
| `Backend — 284 tests` | 8–15 min | The suite passes, including real model inference |
| `Frontend — typecheck & build` | 2–4 min | No type errors, `next build` clean |
| `Build images & push` | 15–25 min | Both Dockerfiles work; images land in GHCR |
| `Deploy to the host` | 3–6 min | Stack is up and all four models report READY |

The deploy job's smoke test waits up to five minutes for
`/api/system/health`, because `WARM_MODELS_AT_STARTUP=true` means the backend
loads three YOLO models and DINOv2 *before* it answers anything. That is the
whole point: the first real visitor never pays that cost.

### Verify by hand

```bash
curl -fsS https://claimward.duckdns.org/api/system/health
curl -fsS https://claimward.duckdns.org/api/system/ai-readiness
```

**Expected:** health returns a JSON ok; ai-readiness lists
`ingredients_detect`, `spillage_detect`, `foreign_object_detect` and `siamese`,
each `READY`. Any `UNAVAILABLE` means a weight file did not make it into the
image — check `docker compose logs backend` on the server.

Then open `https://claimward.duckdns.org` in a browser. You should get a
padlock and the four role portals, each enterable in one click.

---

## 9. The deadline — READ THIS BEFORE YOU DEPLOY

This account is on the **new AWS Free Plan** (opened 2026-09-27), not a legacy
account with promotional credits. That distinction matters more than the
credit balance does:

| | |
|---|---|
| Credits available | **$95.20** ($75.20 Free Tier + $20 EC2 activity) |
| Credit expiry shown in console | 2027-09-27 |
| **Free Plan ends** | **~2027-03-27** — six months from account opening |
| EC2 t3.small burn rate | ~$23/mo all-in (compute $16.35 + 30 GiB gp3 $2.74 + IPv4 $3.65) → credits last **~4.1 months**, i.e. into **April 2027** |
| **Effective deadline** | **late March 2027**, whichever comes first |

**What happens at the deadline is worse than the credits simply stopping.** On
the new Free Plan the account ends at six months *or* when credits run out,
whichever is first — and AWS then **suspends or closes the account**. Your
instance, its volume and the database go with it. There is a **90-day grace
period** in which upgrading to the Paid plan restores everything; after that it
is permanently deleted.

So there are only two acceptable outcomes, and "do nothing" is not one of them:

1. **Upgrade to the Paid plan before the Free Plan ends (~late March 2027)** — the
   account survives, unused credits carry over, and you then pay ~$23/month.
2. **Migrate off AWS before late March 2027** and let the account lapse.

> **Do not join an AWS Organization.** It force-upgrades the account to Paid
> *and*, by several accounts, expires the free credits immediately. There is no
> way back.

**Plan the migration for February 2027, not March.** A month of slack, while
the old deployment is still serving, is the difference between a calm switch
and a dead resume link.

---

### Nothing migrates itself

### Set a billing alarm now

**Where:** `https://console.aws.amazon.com/billing/home#/preferences`

1. Enable **Receive Free Tier Alerts** and **Receive Billing Alerts**, with
   your email
2. Then **CloudWatch → Alarms → Create alarm → Billing → Total Estimated
   Charge**, threshold **$1**

Threshold $1, not $20: while credit is covering the bill, estimated charges
stay at zero. The moment anything is actually charged to you, the credit has
run out. That alarm *is* the expiry notification.

**Also put 2027-02-15 in your calendar**, with a link to this section. The
billing alarm tells you when the money ran out; the calendar entry is what
gets you moving a month *before* the account can be suspended.

### The two options when it does

**Option A — keep it on AWS: $24/month.** Nothing to do but pay.

**Option B — move to free hosting: $0/month.** The backend image already runs
anywhere, so this is configuration, not a rewrite:

1. Create a **Hugging Face Space**, SDK **Docker**, hardware **CPU Basic**
   (2 vCPU / **16 GB RAM** — far more headroom than the Lightsail box), and
   point it at the GHCR backend image.
2. Create a **Neon** free Postgres project; put its connection string in the
   Space's secrets as `DATABASE_URL`.
3. Deploy the frontend to **Vercel** Hobby, with `BACKEND_URL` set to the Space
   URL. *You then re-acquire the problems one origin avoided* — set
   `CORS_ORIGINS` to the Vercel URL, and cap the camera canvas to ~1600 px so
   uploads stay under Vercel's 4.5 MB function body limit.
4. Add a GitHub Actions `schedule:` workflow that hits
   `/api/system/health` every 6 hours. **This is what makes Option B viable:**
   free Spaces sleep after 48 hours idle and wake in 30–60 s, which would be a
   terrible first impression. Pinged every 6 hours it never sleeps, and the
   cold-start problem disappears at zero cost.

> **Verify Option B before you need it.** Reports conflict on whether a *free*
> HF account can still create a **Docker** Space — some say it now requires PRO
> at $9/month. Check that while you still have working hosting, not in a panic
> after the link has gone down.

---

## 10. Operations

Run these on the server, from `/opt/claimward`.

```bash
# What is running, and is it healthy?
docker compose -f docker-compose.prod.yml --env-file .env.prod ps

# Logs. The backend logs JSON, one object per line.
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f backend
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f caddy

# Memory. This is the number to watch on a 4 GB box.
docker stats --no-stream

# Roll back to a specific commit by hand.
IMAGE_TAG=<sha> docker compose -f docker-compose.prod.yml --env-file .env.prod up -d

# Scrape /metrics, which is deliberately not routed publicly.
docker compose -f docker-compose.prod.yml --env-file .env.prod exec backend \
  curl -fsS -H "Authorization: Bearer $METRICS_TOKEN" http://localhost:8000/metrics
```

### Back up the database

Nothing does this for you. The demo data is reproducible from
`scripts/seed_data.py`, so this matters only if you want to keep a specific
walked-through complaint for a presentation:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T db \
  pg_dump -U claimward claimward | gzip > ~/claimward-$(date +%F).sql.gz
```

---

## 11. Known limitations of this deployment

**The database is on someone else's free tier.** Neon suspends an idle project
after 5 minutes and allows 0.5 GiB and 190 compute-hours a month. Nothing here
approaches the storage or compute ceilings, and `pool_pre_ping=True` makes the
suspend/resume cycle invisible to a request — but it is a free tier, and free
tiers change. If Neon ever becomes unsuitable, `DATABASE_URL` is the only thing
that has to change; nothing in the application knows where Postgres lives.

**There is no database backup.** Neon's free tier keeps a 24-hour restore
window and that is the whole of it. For a demonstration holding seeded data
that a 24-hour refresh deliberately resets, this is the right trade rather than
an oversight — but it means the deployment is not a place to put anything you
would mind losing.

**2 GiB leaves no room for a second workload.** The measured footprint is
~1.81 GiB of 2 GiB. Do not run anything else on this instance — not a second
project, not a database, not a build. `docker build` on the box will OOM; CI
builds the images on GitHub's runners for exactly this reason.


Stated here for the same reason the README states the model limitations.

1. **Evidence photographs live on a Docker volume on one server.** They survive
   container replacement and redeploys, but not loss of the instance. There is
   no object-storage backend yet — `storage_service.py` has the abstraction and
   only the local-disk implementation. This is listed as open in the README.
2. **One worker, deliberately.** The in-process 24-hour demo scheduler would
   run once per worker, and `prometheus-client` counters are per-process, so a
   scrape would appear to jump backwards. Concurrency comes from async handlers
   and the threadpool. A single visitor can still occupy a model for seconds at
   a time.
3. **`DEMO_LOGIN_ENABLED=true`** — one-click entry to four role portals, one of
   them admin, with no password. That is intentional and is why the deployment
   runs `ENVIRONMENT=demo` rather than `production`: the transport guarantees
   are enforced identically, but the switch that would refuse to boot is the
   feature here. **Never point this configuration at real data.**
4. **No JWT revocation.** Logout deletes the cookie; a captured token stays
   valid up to 7 days. Open in the README.
5. **Rate limits are per-IP via `X-Forwarded-For` from Caddy.** This is correct
   only because nothing but Caddy can reach the backend port. If the backend
   port is ever published, the header becomes client-settable and the limits
   become bypassable.
6. **No database backups by default.** See §10.
