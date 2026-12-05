import os
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]

# Session-signing keys that must never be accepted.
#
# The first entry was this project's committed `.env.example` value, and
# `docs/SETUP.md` told readers the example worked for local development -- so
# every developer who followed the setup copied a *public* key into their .env.
# It signs the session JWT, which carries `role`, so anyone who read the public
# repository could mint an admin token against a deployment still using it.
#
# This is why the check rejects by VALUE and not merely by presence: a
# presence-only check passes happily on a key published on GitHub. Rotating the
# key without blocklisting the old one would also leave a stale deployment
# booting on it quite happily.
BLOCKED_SECRET_KEYS = frozenset({
    "foodguard-super-secret-production-mvp-key-32chars-min-length-safe",
    # Was hardcoded in docker-compose.yml and committed, so it is public for
    # the same reason as the entry above: anyone who read the repository could
    # mint an admin token against a deployment still using it. It passed the
    # length check and would have booted.
    "foodguard-production-super-secret-key-32chars-minimum-length",
    "changeme",
    "change-me",
    "secret",
    "your-secret-key-here",
})

# 32 bytes is the output size of SHA-256, the HS256 digest. A shorter key than
# the digest it produces adds no security.
SECRET_KEY_MIN_LENGTH = 32

_GENERATE_HINT = (
    "Generate one with:\n"
    "    python -c \"import secrets; print(secrets.token_urlsafe(48))\"\n"
    "and set it in your .env file as SECRET_KEY=<value>"
)

class Settings(BaseSettings):
    # SettingsConfigDict, not pydantic's plain ConfigDict: BaseSettings only
    # honours its own config type, and without it the .env file is not read --
    # which would silently leave DATABASE_URL and GROQ_API_KEY unset.
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="allow",
    )

    PROJECT_NAME: str = "LY FoodGuard"
    API_V1_STR: str = "/api"
    
    # Security
    #
    # No default. Read from the environment or .env by BaseSettings, then
    # checked by the validator below -- an unset, too-short or publicly known
    # key stops the process at import rather than silently signing sessions
    # with something forgeable.
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    COOKIE_NAME: str = "foodguard_session"

    # One-click entry to the four role portals.
    #
    # This is a portfolio deployment of something that imitates a food
    # delivery platform. There is no sign-up, because there is nothing real to
    # sign up to, so a first-time visitor otherwise cannot see any of it.
    #
    # The alternative was publishing the seeded passwords, either in the client
    # bundle or in the README. Both are equally public once the repository is,
    # and both leave hard-coded credentials in the source for a reviewer to
    # find. This keeps the password server-side: the endpoint takes a role,
    # not a password, and issues the ordinary session.
    #
    # Turn it OFF for any deployment holding real data. It is a deliberate
    # authentication bypass for named demonstration accounts, and nothing else
    # about it is safe to assume.
    DEMO_LOGIN_ENABLED: bool = True

    # The 24-hour demonstration refresh. Wipes orders, complaints, evidence
    # photographs and trust scores, and restores the menus. Anything holding
    # real data must turn this off: what it does is not recoverable.
    DEMO_REFRESH_ENABLED: bool = True

    # The seeded account that each role's button signs in as. Emails, never
    # passwords. Overridable so a deployment can point them at its own seed.
    DEMO_CUSTOMER_EMAIL: str = "customer1@foodguard.local"
    DEMO_RESTAURANT_EMAIL: str = "olive@foodguard.local"
    DEMO_DELIVERY_EMAIL: str = "delivery1@foodguard.local"
    DEMO_ADMIN_EMAIL: str = "admin@foodguard.local"

    # Deployment posture
    #
    # ENVIRONMENT is not decoration: the model validator below uses it to
    # refuse the combinations that quietly leak a session in production but
    # look fine in development.
    #
    # Three values are meaningful:
    #
    #   development  local, plain HTTP, everything permitted.
    #   demo         HOSTED, but holding nothing real. Transport is enforced
    #                exactly as in production -- HTTPS-only cookie, explicit
    #                https:// CORS origins -- while the two demo switches are
    #                allowed, because a portfolio deployment nobody can log
    #                into shows nothing.
    #   production   hosted and holding real data. Everything above, plus both
    #                demo switches must be off.
    #
    # `demo` exists because the hosted deployment of this project is genuinely
    # neither of the other two, and the honest options were both bad: calling
    # it `production` makes it refuse to boot (DEMO_LOGIN_ENABLED defaults to
    # true and the validator rejects it), while calling it `development`
    # silently discards the COOKIE_SECURE and CORS checks -- the deployment
    # would serve a session cookie over plain HTTP and nothing would complain.
    # Naming the posture keeps the transport guarantees and drops only the
    # guarantee that does not apply.
    ENVIRONMENT: str = "development"

    # ── Observability (see docs/OBSERVABILITY_PLAN.md) ────────────────
    #
    # JSON by default because the deployment target is a container and
    # whatever collects stdout wants one object per line. A developer reading
    # a terminal wants the opposite, so LOG_JSON=false gives the coloured
    # console renderer.
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True
    # Unset means Sentry is off, which is the right default: a developer
    # running locally should not post their stack traces anywhere. Set it only
    # for the hosted deployment.
    SENTRY_DSN: str = ""
    # Who may scrape /metrics. A Prometheus server cannot log in, so a bearer
    # token is the practical gate; unset, the endpoint falls back to requiring
    # the admin role, so it is never open. Request volumes and route names are
    # infrastructure detail, not public information.
    METRICS_TOKEN: str = ""
    # Load all four models at startup instead of on the first complaint.
    # Default False so the test suite and a quick local boot do not pay ~1 GB
    # of model loading they may never use; true for anything hosted, where the
    # first real complaint should not pay it either.
    WARM_MODELS_AT_STARTUP: bool = False

    # Send the session cookie only over HTTPS. False locally, because local
    # development is plain HTTP and the cookie would never be sent at all;
    # mandatory in production, where a cookie without it travels in clear text
    # on the first plain-HTTP request to the domain.
    COOKIE_SECURE: bool = False

    # Comma-separated, deliberately a string rather than list[str]:
    # pydantic-settings parses a complex-typed field from the environment as
    # JSON *before* any validator runs, so `list[str]` would require
    # CORS_ORIGINS=["http://a","http://b"] in .env and raise a SettingsError on
    # anything else. A string with a parsing property keeps .env readable and
    # works across pydantic-settings versions. Read it via `.cors_origins`.
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    
    # Database
    #
    # No default, and deliberately not a SQLite one. A SQLite fallback here is
    # worse than no fallback at all: a deployment with DATABASE_URL unset would
    # start *successfully* on a file on the container's ephemeral disk, serve
    # real orders and refunds, and lose all of it on the next restart --
    # silently, with no error anywhere. Refusing to boot is the correct
    # behaviour.
    #
    # SQLite is still used by tests/conftest.py, which sets DATABASE_URL
    # itself. The engine keeps its SQLite branch for exactly that.
    DATABASE_URL: str = ""
    
    # Storage
    STORAGE_DIR: Path = ROOT_DIR / "storage"
    EVIDENCE_DIR: Path = ROOT_DIR / "storage" / "evidence"
    MENU_IMAGES_DIR: Path = ROOT_DIR / "storage" / "menu"
    RESTAURANT_IMAGES_DIR: Path = ROOT_DIR / "storage" / "restaurants"
    
    # LLM orchestrator (Groq). Absent key is not fatal: the complaint chat
    # falls back to its deterministic path. See llm_orchestrator (Phase 5).
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    # 8s, not 20s. A 20-second wait in a live chat is already a broken
    # experience, and the deterministic fallback is strictly better than the
    # wait: it asks the same question with buttons instead of free text and
    # every verdict, refund and score is identical either way. Shorter also
    # means the circuit breaker in llm_orchestrator notices an outage in ~24s
    # rather than ~60s.
    GROQ_TIMEOUT_SECONDS: float = 8.0
    # Cost per million tokens, for the telemetry panel. Zero by default, which
    # makes cost report as "unknown" rather than wrong: the published figures
    # could not be confirmed against Groq's own pricing page (third-party
    # trackers said $0.075/$0.30 per Mtok, Groq's launch post said $0.10/$0.50),
    # and a price baked into code goes stale without anyone noticing. Set these
    # from the live pricing page and the figure appears everywhere at once.
    GROQ_COST_PER_MTOK_IN: float = 0.0
    GROQ_COST_PER_MTOK_OUT: float = 0.0

    # File upload limits
    MAX_FILE_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB
    ALLOWED_IMAGE_MIMES: list[str] = ["image/jpeg", "image/png", "image/webp"]
    ALLOWED_IMAGE_EXTS: list[str] = [".jpg", ".jpeg", ".png", ".webp"]

    @field_validator("SECRET_KEY")
    @classmethod
    def _validate_secret_key(cls, value: str) -> str:
        """Refuse to run on a key that cannot protect a session.

        Three distinct failures, each with its own message, because the fix
        differs: nothing set, something too short, or something public.
        """
        key = (value or "").strip()

        if not key:
            raise ValueError(
                "SECRET_KEY is not set. It signs the session cookie, so the "
                "application will not start without one.\n" + _GENERATE_HINT
            )

        if key in BLOCKED_SECRET_KEYS:
            raise ValueError(
                "SECRET_KEY is set to a publicly known value. This string was "
                "committed to this repository's .env.example, so anyone who "
                "has read the repository can forge a session token for any "
                "user -- including an admin. It must be replaced, not just "
                "kept out of new deployments.\n" + _GENERATE_HINT
            )

        if len(key) < SECRET_KEY_MIN_LENGTH:
            raise ValueError(
                f"SECRET_KEY is {len(key)} characters; at least "
                f"{SECRET_KEY_MIN_LENGTH} are required, because HS256 produces "
                f"a 32-byte digest and a shorter key adds no security.\n"
                + _GENERATE_HINT
            )

        return key

    @field_validator("DATABASE_URL")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        url = (value or "").strip()
        if not url:
            raise ValueError(
                "DATABASE_URL is not set. PostgreSQL is required:\n"
                "    createdb foodguard\n"
                "    DATABASE_URL=postgresql://localhost/foodguard   # in .env\n"
                "See docs/SETUP.md step 3. There is deliberately no SQLite "
                "fallback -- one would let a deployment start on an ephemeral "
                "disk and lose every order on restart."
            )
        return url

    @property
    def cors_origins(self) -> list[str]:
        """CORS_ORIGINS split into a list, empties dropped."""
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def is_demo(self) -> bool:
        """A hosted deployment that deliberately holds nothing real."""
        return self.ENVIRONMENT.strip().lower() == "demo"

    @property
    def is_hosted(self) -> bool:
        """Reachable over the internet, so the transport checks apply.

        Both `production` and `demo` are served over HTTPS by a reverse proxy
        and both set a session cookie, so the cookie and CORS rules are
        identical for them. Only the demo switches differ.
        """
        return self.is_production or self.is_demo

    @model_validator(mode="after")
    def _validate_deployment_posture(self) -> "Settings":
        """Refuse development-only settings on a hosted deployment.

        These are the mistakes that are invisible until they are exploited, so
        they fail at startup instead: a deployment that boots is a deployment
        someone will trust.

        Split in two deliberately. The TRANSPORT checks -- secure cookie,
        explicit https:// origins -- apply to `production` and `demo` alike,
        because both are served over the internet and both hand out a session
        cookie; a demo that leaks its session is still leaking a session. The
        DEMO SWITCH checks apply only to `production`, because on a demo
        deployment they are the feature rather than the fault.
        """
        if not self.is_hosted:
            return self

        posture = self.ENVIRONMENT.strip().lower()

        if not self.COOKIE_SECURE:
            raise ValueError(
                f"COOKIE_SECURE must be true when ENVIRONMENT={posture}. The "
                "session cookie would otherwise be sent over plain HTTP and "
                "could be read in transit. Set COOKIE_SECURE=true in .env."
            )

        if "*" in self.cors_origins:
            raise ValueError(
                f"CORS_ORIGINS cannot be '*' when ENVIRONMENT={posture}. The "
                "API is served with allow_credentials=True, and a wildcard "
                "origin with credentials is both rejected by browsers and an "
                "invitation to cross-site request forgery. List the exact "
                "frontend origin(s) instead."
            )

        insecure = [o for o in self.cors_origins if o.startswith("http://")]
        if insecure:
            raise ValueError(
                "CORS_ORIGINS contains plain-HTTP origin(s) "
                f"{insecure} while ENVIRONMENT={posture}. A secure cookie is "
                "never sent to them, so login would silently fail. Use https://."
            )

        # From here down: production only. On `demo` these switches are the
        # entire point -- a visitor with no account must still be able to see
        # all four role portals.
        if not self.is_production:
            return self

        if self.DEMO_LOGIN_ENABLED:
            raise ValueError(
                "DEMO_LOGIN_ENABLED must be false when ENVIRONMENT=production. "
                "It is an authentication bypass: /auth/demo-login issues a "
                "session for four named accounts, one of them an admin, "
                "without a password. It defaults to true because the whole "
                "point of the demo is that a visitor can look around -- which "
                "is exactly why it has to be refused here rather than left to "
                "be remembered. Set DEMO_LOGIN_ENABLED=false in .env."
            )

        if self.DEMO_REFRESH_ENABLED:
            raise ValueError(
                "DEMO_REFRESH_ENABLED must be false when ENVIRONMENT=production. "
                "The 24-hour refresh deletes and reseeds demonstration data, "
                "and what it deletes is not recoverable. Set "
                "DEMO_REFRESH_ENABLED=false in .env."
            )

        return self


settings = Settings()

# Ensure storage directories exist inside project root
settings.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
settings.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
settings.MENU_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
settings.RESTAURANT_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
