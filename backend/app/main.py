import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from .config import get_settings
from .database import Base, SessionLocal, engine
from .models import User
from .routes import attendance, auth, cameras, groups, kiosk, live, persons, reports, users, worker
from .security import hash_password
from .services.live import broadcaster

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


def init_db() -> None:
    s = get_settings()
    if s.db_init == "skip":  # migrations are run separately (Kubernetes init container)
        return
    if s.db_init == "create":
        Base.metadata.create_all(engine)
        return
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", s.database_url)
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")


def bootstrap_admin() -> None:
    s = get_settings()
    with SessionLocal() as db:
        if (db.scalar(select(func.count(User.id))) or 0) == 0:
            db.add(User(username=s.admin_username, password_hash=hash_password(s.admin_password), role="admin"))
            db.commit()
            log.info("Created the first admin user '%s' from ADMIN_USERNAME/ADMIN_PASSWORD", s.admin_username)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    bad = s.insecure_defaults()
    if bad and s.environment == "production":
        raise RuntimeError("Refusing to start in production with insecure settings: " + ", ".join(bad))
    if bad:
        log.warning("Insecure default settings (fine for local testing only): %s", ", ".join(bad))
    if s.require_consent is False:
        log.warning("REQUIRE_CONSENT is off: face photos can be added without recorded consent")
    init_db()
    bootstrap_admin()
    s.media_dir.mkdir(parents=True, exist_ok=True)
    await broadcaster.start(s.redis_url)
    yield
    await broadcaster.stop()


_dev = get_settings().environment != "production"
# API docs under /api so they work through the dashboard's proxy; hidden in production.
app = FastAPI(title="Face Attendance API", version="2.0.0", lifespan=lifespan,
              docs_url="/api/docs" if _dev else None, redoc_url=None,
              openapi_url="/api/openapi.json" if _dev else None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    if request.url.path.startswith("/api/") and "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal error. It has been logged."}, status_code=500)


for r in (auth.router, users.router, groups.router, persons.router, attendance.router, reports.router,
          cameras.router, worker.router, kiosk.router, live.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok"}
