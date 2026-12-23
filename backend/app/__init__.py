import gzip
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import click
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, request, send_from_directory
from flask_cors import CORS
from werkzeug.security import safe_join
from flask_jwt_extended import JWTManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData, event, inspect, text
from sqlalchemy.engine import Engine
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

# Named constraints keep future migrations portable between SQLite and Postgres.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

db = SQLAlchemy(metadata=MetaData(naming_convention=NAMING_CONVENTION))
jwt = JWTManager()
migrate = Migrate()

from app.utils.security_headers import PERMISSIONS_POLICY, content_security_policy  # noqa: E402  (needs nothing from this module)

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
PLACEHOLDER_SECRETS = {"change-me", "change-this-too", "replace-with-a-long-random-value"}


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _record):
    # SQLite ignores foreign keys unless asked; enforce them so local behaviour matches Postgres.
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def normalize_database_url(url):
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _minutes(name, default):
    return timedelta(minutes=int(os.getenv(name, default)))


def build_config():
    """Read settings from the environment. Production (the default) fails closed.

    APP_ENV=staging is a public test copy: production's security (real secrets, secure cookies,
    two-step sign-in), but emails may go to the server log and payments to the test checkout, so
    it runs before there's an email provider or a payment account (see SETUP.md, Deploying)."""
    env = os.getenv("APP_ENV", "production").strip().lower()
    is_production = env not in {"development", "test"}
    is_staging = env == "staging"

    secret_key = os.getenv("SECRET_KEY", "")
    jwt_secret_key = os.getenv("JWT_SECRET_KEY", "")
    # The site's address; on Render, its own onrender.com address until a domain is set.
    app_url = (os.getenv("APP_URL", "").strip() or os.getenv("RENDER_EXTERNAL_URL", "").strip()).rstrip("/")
    origins = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()]
    if not origins and is_production and app_url:
        # The web app is served from the same site as the API (the Docker image).
        origins = [app_url]
    database_url = os.getenv("DATABASE_URL", "")
    email_backend = os.getenv("EMAIL_BACKEND", "smtp" if is_production and not is_staging else "log").strip().lower()
    email_from = os.getenv("EMAIL_FROM", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    test_outbox = os.getenv("TEST_OUTBOX") == "1"
    # Text messages: "log" (the default) never sends or costs anything.
    sms_backend = os.getenv("SMS_BACKEND", "log").strip().lower()
    sms_needs = {"africastalking": ("SMS_USERNAME", "SMS_API_KEY"), "twilio": ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "SMS_SENDER"), "whatsapp": ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID", "WHATSAPP_TEMPLATE")}
    if sms_backend not in ("log", *sms_needs):
        raise RuntimeError(f"SMS_BACKEND must be log, africastalking, twilio or whatsapp, not {sms_backend!r}")
    missing_sms = [name for name in sms_needs.get(sms_backend, ()) if not os.getenv(name, "").strip()]
    if missing_sms:
        raise RuntimeError(f"SMS_BACKEND={sms_backend} needs {', '.join(missing_sms)} (see SETUP.md, Text messages)")
    if 0 < len(os.getenv("SMS_INBOUND_TOKEN", "").strip()) < 24:
        raise RuntimeError("SMS_INBOUND_TOKEN must be at least 24 random characters: it is the secret part of the replies address")

    if is_production:
        problems = []
        for name, value in (("SECRET_KEY", secret_key), ("JWT_SECRET_KEY", jwt_secret_key)):
            if len(value) < 32 or value in PLACEHOLDER_SECRETS:
                problems.append(f"{name} must be a random value of at least 32 characters")
        if not origins or "*" in origins:
            problems.append("CORS_ORIGINS must list your frontend origin(s); '*' is not allowed")
        if not database_url:
            problems.append("DATABASE_URL must be set")
        if not app_url.startswith("https://"):
            problems.append("APP_URL must be the https:// address of your site (it goes into links in emails)")
        if is_staging and email_backend == "log":
            email_from = email_from or "MechanicPro (staging) <no-reply@mechanicpro.test>"
        elif email_backend != "smtp" or not smtp_host or not email_from:
            problems.append("Email must be set up: EMAIL_BACKEND=smtp with SMTP_HOST and EMAIL_FROM (see SETUP.md, Email)")
        if test_outbox:
            problems.append("TEST_OUTBOX is only for the browser tests")
        if problems:
            raise RuntimeError(
                "Refusing to start in production mode (set APP_ENV=development for local work):\n- "
                + "\n- ".join(problems)
            )
    else:
        secret_key = secret_key or "local-development-secret-not-for-production"
        jwt_secret_key = jwt_secret_key or "local-development-jwt-secret-not-for-production"
        origins = origins or DEV_ORIGINS
        database_url = database_url or "sqlite:///mechanic_pro.db"
        app_url = app_url or origins[0].rstrip("/")
        email_from = email_from or "MechanicPro <no-reply@mechanicpro.test>"

    return {
        "APP_ENV": env,
        "IS_PRODUCTION": is_production,
        "IS_STAGING": is_staging,
        # Which build is running, for the health check and error reports (Render sets RENDER_GIT_COMMIT).
        "VERSION": (os.getenv("GIT_SHA") or os.getenv("RENDER_GIT_COMMIT") or "dev")[:12],
        # The built web app (frontend/dist), served from the same site as the API. Set in the Docker
        # image; unset in development, where Vite serves it.
        "FRONTEND_DIST": os.getenv("FRONTEND_DIST", "").strip(),
        # Error reports to Sentry (sentry.io) when set; otherwise errors go to the server log only.
        "SENTRY_DSN": os.getenv("SENTRY_DSN", "").strip(),
        "SECRET_KEY": secret_key,
        "JWT_SECRET_KEY": jwt_secret_key,
        "JWT_ACCESS_TOKEN_EXPIRES": _minutes("JWT_ACCESS_MINUTES", 30),
        "JWT_REFRESH_TOKEN_EXPIRES": _minutes("JWT_REFRESH_MINUTES", 60 * 24 * 7),
        "SQLALCHEMY_DATABASE_URI": normalize_database_url(database_url),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "CORS_ORIGINS": origins,
        "LOGIN_RATE_LIMIT": os.getenv("LOGIN_RATE_LIMIT", "10 per minute;50 per hour"),
        # Wrong feedback links from one address (stops guessing the one-time links).
        "FEEDBACK_RATE_LIMIT": os.getenv("FEEDBACK_RATE_LIMIT", "20 per hour"),
        # The public API: requests per API key.
        "API_RATE_LIMIT": os.getenv("API_RATE_LIMIT", "120 per minute;5000 per day"),
        # Webhooks: new deliveries go once each response has been sent, and a run of them starts no new
        # try after WEBHOOKS_TIME_BUDGET seconds (well inside GUNICORN_TIMEOUT). Tests deliver while the
        # request runs (WEBHOOKS_INLINE) and allow private addresses (WEBHOOKS_ALLOW_PRIVATE).
        "WEBHOOKS_AFTER_RESPONSE": True,
        "WEBHOOKS_TIME_BUDGET": int(os.getenv("WEBHOOKS_TIME_BUDGET", "50")),
        "WEBHOOKS_INLINE": False,
        "WEBHOOKS_ALLOW_PRIVATE": False,
        # Workflow automations: at most this many rule runs per company an hour.
        "AUTOMATION_HOURLY_LIMIT": int(os.getenv("AUTOMATION_HOURLY_LIMIT", "200")),
        # Account emails (verification, password reset) one address can be sent.
        "EMAIL_RATE_LIMIT": os.getenv("EMAIL_RATE_LIMIT", "1 per minute;5 per hour"),
        # "Try the demo": private demo companies one visitor (IP address) can start.
        "DEMO_RATE_LIMIT": os.getenv("DEMO_RATE_LIMIT", "10 per hour"),
        # "Export my data": a whole company's data in one ZIP, so not too often.
        "EXPORT_RATE_LIMIT": os.getenv("EXPORT_RATE_LIMIT", "3 per hour"),
        # The public address of the web app, used in links inside emails.
        "APP_URL": app_url,
        # Email: "log" writes emails to the server log (development); "smtp" sends them (production).
        "EMAIL_BACKEND": email_backend,
        "EMAIL_FROM": email_from,
        "SMTP_HOST": smtp_host,
        "SMTP_PORT": int(os.getenv("SMTP_PORT", "587")),
        "SMTP_USERNAME": os.getenv("SMTP_USERNAME", ""),
        "SMTP_PASSWORD": os.getenv("SMTP_PASSWORD", ""),
        "SMTP_SECURITY": os.getenv("SMTP_SECURITY", "starttls").strip().lower(),
        "SMS_BACKEND": sms_backend,
        "SMS_USERNAME": os.getenv("SMS_USERNAME", "").strip(),
        "SMS_API_KEY": os.getenv("SMS_API_KEY", "").strip(),
        "SMS_SENDER": os.getenv("SMS_SENDER", "").strip(),
        # WhatsApp Business Cloud API (the same customer messages, sent as an approved template).
        # The secret part of the address providers post replies to (STOP, START); empty means off.
        "SMS_INBOUND_TOKEN": os.getenv("SMS_INBOUND_TOKEN", "").strip(),
        # Where people report security problems (an email address or an https:// page): served as
        # /.well-known/security.txt. Unset, that file is not served.
        "SECURITY_CONTACT": os.getenv("SECURITY_CONTACT", "").strip(),
        # Where "Report a problem" (Settings) sends reports: the support inbox of whoever runs the app.
        "SUPPORT_EMAIL": os.getenv("SUPPORT_EMAIL", "").strip(),
        "SMS_INBOUND_RATE_LIMIT": os.getenv("SMS_INBOUND_RATE_LIMIT", "120 per minute"),
        "WHATSAPP_TOKEN": os.getenv("WHATSAPP_TOKEN", "").strip(),
        "WHATSAPP_PHONE_ID": os.getenv("WHATSAPP_PHONE_ID", "").strip(),
        "WHATSAPP_TEMPLATE": os.getenv("WHATSAPP_TEMPLATE", "").strip(),
        "WHATSAPP_LANGUAGE": os.getenv("WHATSAPP_LANGUAGE", "en").strip(),
        "TWILIO_ACCOUNT_SID": os.getenv("TWILIO_ACCOUNT_SID", "").strip(),
        "TWILIO_AUTH_TOKEN": os.getenv("TWILIO_AUTH_TOKEN", "").strip(),
        # Lets the browser tests read the emails the app "sent" in log mode. Refused in production.
        "TEST_OUTBOX": test_outbox,
        # Protects /api/cron/daily, the daily clean-up a scheduler calls. Unset: the URL doesn't exist.
        "CRON_SECRET": os.getenv("CRON_SECRET", ""),
        "TRUSTED_PROXY_COUNT": int(os.getenv("TRUSTED_PROXY_COUNT", "0")),
        # Photos, videos and signatures: "local" disk (development) or "s3" (any S3-compatible
        # bucket: Cloudflare R2, Backblaze B2, AWS S3...). See SETUP.md.
        "STORAGE_BACKEND": os.getenv("STORAGE_BACKEND", "local").strip().lower(),
        "STORAGE_LOCAL_DIR": os.getenv("STORAGE_LOCAL_DIR", ""),
        "S3_BUCKET": os.getenv("S3_BUCKET", ""),
        "S3_ENDPOINT_URL": os.getenv("S3_ENDPOINT_URL", ""),
        "S3_REGION": os.getenv("S3_REGION", "auto"),
        "S3_ACCESS_KEY_ID": os.getenv("S3_ACCESS_KEY_ID", ""),
        "S3_SECRET_ACCESS_KEY": os.getenv("S3_SECRET_ACCESS_KEY", ""),
        # M-Pesa prompts: per person and per company (each one makes a customer's phone ring), and callbacks per address.
        # An optional virus scanner (ClamAV's clamd). Empty: files are checked by type only.
        "CLAMAV_HOST": os.getenv("CLAMAV_HOST", "").strip(),
        "CLAMAV_PORT": int(os.getenv("CLAMAV_PORT", "3310")),
        # Costly things, per signed-in person: uploads, PDFs and exports, chat, service requests, invitations.
        # The AI assistant is off unless a key is set; the model, the size of a question and an
        # answer, and the caps on how much it can be used (questions a month, per company and in all).
        "ANTHROPIC_API_KEY": os.getenv("ANTHROPIC_API_KEY", "").strip(),
        "AI_MODEL": os.getenv("AI_MODEL", "claude-haiku-5-5").strip(),
        "AI_MAX_QUESTION_CHARS": int(os.getenv("AI_MAX_QUESTION_CHARS", "500")),
        "AI_MAX_OUTPUT_TOKENS": int(os.getenv("AI_MAX_OUTPUT_TOKENS", "500")),
        "AI_RATE_LIMIT": os.getenv("AI_RATE_LIMIT", "5 per minute;30 per day"),
        "AI_COMPANY_MONTHLY_CAP": int(os.getenv("AI_COMPANY_MONTHLY_CAP", "300")),
        "AI_SITE_MONTHLY_CAP": int(os.getenv("AI_SITE_MONTHLY_CAP", "5000")),
        "UPLOAD_RATE_LIMIT": os.getenv("UPLOAD_RATE_LIMIT", "30 per minute;600 per day"),
        "PDF_RATE_LIMIT": os.getenv("PDF_RATE_LIMIT", "20 per minute;400 per day"),
        "MESSAGE_RATE_LIMIT": os.getenv("MESSAGE_RATE_LIMIT", "30 per minute;1000 per day"),
        "REQUEST_RATE_LIMIT": os.getenv("REQUEST_RATE_LIMIT", "10 per hour;40 per day"),
        "INVITE_RATE_LIMIT": os.getenv("INVITE_RATE_LIMIT", "20 per hour;100 per day"),
        "MPESA_RATE_LIMIT": os.getenv("MPESA_RATE_LIMIT", "5 per minute;40 per day"),
        "MPESA_CALLBACK_RATE_LIMIT": os.getenv("MPESA_CALLBACK_RATE_LIMIT", "120 per minute"),
        # Live M-Pesa (real money) stays refused until the server's owner sets this to 1.
        "MPESA_ALLOW_PRODUCTION": os.getenv("MPESA_ALLOW_PRODUCTION", "0") == "1",
        "MAX_PHOTO_MB": int(os.getenv("MAX_PHOTO_MB", "10")),
        "MAX_VIDEO_MB": int(os.getenv("MAX_VIDEO_MB", "50")),
        "MAX_DOCUMENT_MB": int(os.getenv("MAX_DOCUMENT_MB", "25")),
        # No request body may be bigger than the biggest allowed file (plus a little); uploads have their own tighter limits.
        "MAX_CONTENT_LENGTH": (max(int(os.getenv("MAX_PHOTO_MB", "10")), int(os.getenv("MAX_VIDEO_MB", "50")), int(os.getenv("MAX_DOCUMENT_MB", "25"))) + 2) * 1024 * 1024,
        "MAX_VIDEO_SECONDS": int(os.getenv("MAX_VIDEO_SECONDS", "60")),
        # Planning technicians' routes (app/services/routing.py): drive times from OpenRouteService
        # with a key, else straight lines driven at this average speed.
        # Calls to the routing service (it has a quota, and may bill): each company, and the site as a whole,
        # get a budget; past it, plans use straight-line estimates instead. Size the site's to your plan.
        "ROUTING_COMPANY_LIMIT": os.getenv("ROUTING_COMPANY_LIMIT", "20 per minute;300 per day"),
        "ROUTING_SITE_LIMIT": os.getenv("ROUTING_SITE_LIMIT", "35 per minute;450 per day"),
        "ROUTING_PROVIDER": os.getenv("ROUTING_PROVIDER", "openrouteservice").strip().lower(),
        "ROUTING_API_KEY": os.getenv("ROUTING_API_KEY", "").strip(),
        "ROUTE_AVERAGE_KMH": float(os.getenv("ROUTE_AVERAGE_KMH", "25")),
        # Taking payment for plans: "test" (a pretend card page, development only), "paystack"
        # (test keys only for now) or "none" (free trials only). See SETUP.md.
        "BILLING_PROVIDER": os.getenv("BILLING_PROVIDER", "none" if is_production and not is_staging else "test").strip().lower(),
        "PAYSTACK_SECRET_KEY": os.getenv("PAYSTACK_SECRET_KEY", "").strip(),
        # Two-step sign-in for everyone (demo copies excepted). Only the API tests turn it off.
        "TWO_FACTOR_REQUIRED": os.getenv("TWO_FACTOR_REQUIRED", "1") != "0" or is_production,
        # Sessions live in httpOnly cookies (unreadable by page scripts), with CSRF protection
        # on every state-changing request. Headers are also accepted for API clients and tests.
        "JWT_TOKEN_LOCATION": ["headers", "cookies"],
        "JWT_COOKIE_SECURE": is_production,
        "JWT_COOKIE_SAMESITE": "Lax",
        "JWT_COOKIE_CSRF_PROTECT": True,
        "JWT_ACCESS_COOKIE_PATH": "/api/",
        "JWT_REFRESH_COOKIE_PATH": "/api/auth/",
        "JWT_SESSION_COOKIE": False,
    }


def init_logging(app):
    """In production, one line per message on stdout (the host keeps the logs), and errors to Sentry
    when SENTRY_DSN is set. Error reports carry the stack trace and the request's method and path,
    not its cookies, its body, the visitor's IP address or the values the code was handling."""
    if app.config["IS_PRODUCTION"] and not app.config.get("TESTING"):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        app.logger.handlers = [handler]
        app.logger.setLevel(logging.INFO)
    if app.config["SENTRY_DSN"]:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration

        sentry_sdk.init(
            dsn=app.config["SENTRY_DSN"],
            integrations=[FlaskIntegration()],
            environment=app.config["APP_ENV"],
            release=app.config["VERSION"],
            send_default_pii=False,
            max_request_body_size="never",
            include_local_variables=False,
            traces_sample_rate=0,
        )


def register_frontend(app):
    """With FRONTEND_DIST set (the Docker image), the built web app is served from the same site as
    the API, so sign-in cookies stay first-party. Hashed files under assets/ are cached for a year;
    the page itself, the service worker and the manifest are always checked, so phones get new
    versions. The app's pages live after "#", so every other path gets the page."""
    dist = app.config["FRONTEND_DIST"]
    if not dist:
        return
    root = Path(dist).resolve()
    if not (root / "index.html").is_file():
        raise RuntimeError(f"FRONTEND_DIST={dist} has no index.html: build the frontend first (npm run build)")

    packed = {}

    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def web_app(path):
        if path == "api" or path.startswith("api/"):
            abort(404)
        if not path or not (root / path).is_file():
            path = "index.html"
        if path.startswith("assets/"):
            safe = safe_join(str(root), path)
            kind = PACKED_TYPES.get(Path(path).suffix)
            if safe and kind and "gzip" in request.headers.get("Accept-Encoding", ""):
                # Hashed files never change: compressed once, then served from memory.
                if path not in packed:
                    packed[path] = gzip.compress(Path(safe).read_bytes(), compresslevel=9)
                response = app.response_class(packed[path], mimetype=kind)
                response.headers["Content-Encoding"] = "gzip"
                response.headers["Vary"] = "Accept-Encoding"
                response.cache_control.public = True
                response.cache_control.max_age = 31536000
            else:
                response = send_from_directory(root, path, max_age=31536000)
            response.cache_control.immutable = True
            return response
        # Flask sends other files as "no-cache": checked with the server every time.
        return send_from_directory(root, path)


# Set here, not guessed: on Windows the registry can name .js text/plain, which browsers refuse to run.
PACKED_TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}


def compress(response):
    """Gzip a JSON answer over 1 KB for a browser that accepts it: lists come to a tenth of their
    size on a phone's connection. Sign-in answers are left alone (they can hold codes, and a
    compressed size can hint at them)."""
    if (
        response.mimetype != "application/json"
        or response.direct_passthrough
        or response.status_code not in (200, 201)
        or "Content-Encoding" in response.headers
        or request.path.startswith("/api/auth/")
        or "gzip" not in request.headers.get("Accept-Encoding", "")
    ):
        return response
    body = response.get_data()
    if len(body) < 1024:
        return response
    response.set_data(gzip.compress(body, compresslevel=5))
    response.headers["Content-Encoding"] = "gzip"
    response.headers["Vary"] = "Accept-Encoding"
    return response


def create_app(overrides=None):
    load_dotenv()
    app = Flask(__name__)
    app.config.update(build_config())
    if overrides:
        app.config.update(overrides)
    init_logging(app)

    if app.config["TRUSTED_PROXY_COUNT"]:
        # Behind a load balancer: take the client IP (used for rate limiting) from X-Forwarded-For.
        count = app.config["TRUSTED_PROXY_COUNT"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=count, x_proto=count, x_host=count)

    from app.services.billing import init_billing
    from app.services.email import init_email
    from app.services.storage import init_storage

    init_storage(app)
    init_billing(app)
    init_email(app)
    from app.services.sms import init_sms

    init_sms(app)
    CORS(app, origins=app.config["CORS_ORIGINS"], supports_credentials=True)

    @app.url_value_preprocessor
    def ids_in_range(_endpoint, values):
        """/api/jobs/<int:jid> and the like: an ID too big for the database is simply not found,
        instead of reaching the database and failing there."""
        from app.utils.validation import DB_INTEGER_MAX

        if any(isinstance(value, int) and value > DB_INTEGER_MAX for value in (values or {}).values()):
            abort(404)

    db.init_app(app)
    jwt.init_app(app)
    migrate.init_app(app, db, render_as_batch=True)
    # Registered first so it runs last: handlers that read the answer (sync's replay copy) see it plain.
    app.after_request(compress)
    from app.services.sync import init_sync

    init_sync(app)

    from app import models  # noqa: F401  (register models for migrations)
    from app.routes.auth import bp as auth
    from app.routes.billing import bp as billing
    from app.routes.catalog import bp as catalog
    from app.routes.checklists import bp as checklists
    from app.routes.company import bp as company
    from app.routes.customers import bp as customers
    from app.routes.demo import bp as demo
    from app.routes.equipment import bp as equipment
    from app.routes.feedback import bp as feedback
    from app.routes.forms import bp as forms
    from app.routes.reliability import bp as reliability
    from app.routes.skills import bp as skills
    from app.routes.automations import bp as automations
    from app.routes.custom import bp as custom
    from app.routes.branches import bp as branches
    from app.routes.sms import bp as sms
    from app.routes.integrations import bp as integrations, feed_bp as calendar_feed
    from app.routes.public_api import bp as public_api
    from app.routes.jobs import bp as jobs
    from app.routes.maintenance import bp as maintenance
    from app.routes.legal import bp as legal
    from app.routes.machines import bp as machines
    from app.routes.media import bp as media
    from app.routes.messages import bp as messages
    from app.routes.notifications import bp as notifications
    from app.routes.reports import bp as reports
    from app.routes.insights import bp as insights
    from app.routes.routes import bp as routes
    from app.routes.invoicing import bp as invoicing
    from app.routes.platform import bp as platform
    from app.routes.mpesa import bp as mpesa
    from app.routes.timeoff import bp as timeoff
    from app.routes.requests import bp as requests
    from app.routes.reviews import bp as reviews
    from app.routes.services import bp as services
    from app.routes.shifts import bp as shifts
    from app.routes.shifts import location_bp as location
    from app.routes.users import bp as users
    from app.routes.worksheet import bp as worksheet
    from app.routes.assistant import bp as assistant

    app.register_blueprint(auth, url_prefix="/api/auth")
    app.register_blueprint(company, url_prefix="/api/company")
    app.register_blueprint(jobs, url_prefix="/api/jobs")
    app.register_blueprint(worksheet, url_prefix="/api/jobs")
    app.register_blueprint(checklists, url_prefix="/api/checklists")
    app.register_blueprint(catalog, url_prefix="/api/catalog")
    app.register_blueprint(customers, url_prefix="/api/customers")
    app.register_blueprint(requests, url_prefix="/api/customers/requests")
    app.register_blueprint(messages, url_prefix="/api/messages")
    app.register_blueprint(machines, url_prefix="/api/machines")
    app.register_blueprint(services, url_prefix="/api/services")
    app.register_blueprint(notifications, url_prefix="/api/notifications")
    app.register_blueprint(reviews, url_prefix="/api/reviews")
    app.register_blueprint(users, url_prefix="/api/users")
    app.register_blueprint(reports, url_prefix="/api/reports")
    app.register_blueprint(insights, url_prefix="/api/insights")
    app.register_blueprint(routes, url_prefix="/api/routes")
    app.register_blueprint(media, url_prefix="/api")
    app.register_blueprint(equipment, url_prefix="/api")
    app.register_blueprint(forms, url_prefix="/api")
    app.register_blueprint(reliability, url_prefix="/api")
    app.register_blueprint(skills, url_prefix="/api")
    app.register_blueprint(automations, url_prefix="/api/automations")
    app.register_blueprint(custom, url_prefix="/api/custom")
    app.register_blueprint(branches, url_prefix="/api/branches")
    app.register_blueprint(sms, url_prefix="/api/sms")
    app.register_blueprint(invoicing, url_prefix="/api/invoicing")
    app.register_blueprint(platform, url_prefix="/api/platform")
    app.register_blueprint(assistant, url_prefix="/api/assistant")
    app.register_blueprint(mpesa, url_prefix="/api/mpesa")
    app.register_blueprint(timeoff, url_prefix="/api/time-off")
    app.register_blueprint(integrations, url_prefix="/api/integrations")
    app.register_blueprint(calendar_feed, url_prefix="/api/calendar")
    app.register_blueprint(public_api, url_prefix="/api/v1")
    app.register_blueprint(shifts, url_prefix="/api/shifts")
    app.register_blueprint(location, url_prefix="/api/location")
    app.register_blueprint(billing, url_prefix="/api")
    app.register_blueprint(demo, url_prefix="/api/demo")
    app.register_blueprint(maintenance, url_prefix="/api/cron")
    app.register_blueprint(legal, url_prefix="/api/legal")
    app.register_blueprint(feedback, url_prefix="/api/feedback")

    @app.cli.command("purge-locations")
    def purge_locations():
        """Delete live positions older than 30 days (run daily in production)."""
        from app.services.location import purge_old_live_points

        removed = purge_old_live_points()
        db.session.commit()
        print(f"Removed {removed} live location point(s) older than 30 days.")

    @app.cli.command("purge-uploads")
    def purge_uploads():
        """Delete uploads that were started but never confirmed within a day (run daily)."""
        from app.services.media import purge_abandoned_uploads

        removed = purge_abandoned_uploads()
        db.session.commit()
        print(f"Removed {removed} abandoned upload(s).")

    @app.cli.command("purge-demos")
    def purge_demos():
        """Delete "Try the demo" companies whose 24 hours are up (run daily)."""
        from app.services.demo import purge_expired

        print(f"Removed {purge_expired()} expired demo company(ies).")

    @app.cli.command("reset-2fa")
    @click.argument("email")
    def reset_2fa(email):
        """Turn off someone's two-step sign-in so they set it up again at their next sign-in.
        For a boss who lost their phone and their backup codes; check who is asking first."""
        from app.models.user import User
        from app.services import audit, two_factor

        user = User.query.filter_by(email=email.strip().lower()).first()
        if not user:
            raise click.ClickException(f"No account uses {email}.")
        two_factor.disable(user)
        user.token_version = (user.token_version or 0) + 1
        audit.record("two_factor_reset", user=user, detail="server command")
        db.session.commit()
        print(f"Two-step sign-in is off for {user.email}; they will set it up again when they sign in.")

    @app.cli.command("make-platform-admin")
    @click.argument("email")
    @click.option("--remove", is_flag=True, help="Take the access away instead.")
    def make_platform_admin(email, remove):
        """Give (or with --remove, take away) access to the platform owners' pages. It is the only
        way to do it: no page or route can. The person needs a manager account first."""
        from app.models.user import User

        user = User.query.filter_by(email=email.strip().lower(), removed_at=None).first()
        if not user or user.role != "boss":
            raise click.ClickException(f"No manager account uses {email}.")
        user.is_platform_admin = not remove
        user.token_version = (user.token_version or 0) + 1
        db.session.commit()
        print(f"{user.email} {'no longer has' if remove else 'now has'} platform owner access; they sign in again.")

    @app.cli.command("delete-due-companies")
    def delete_due_companies():
        """Delete companies whose 30 days after "Delete my company" are up (run daily)."""
        from app.services.company_data import delete_due_companies as run

        print(f"Deleted {run()} company(ies).")

    @app.cli.command("purge-sync-requests")
    def purge_sync_requests():
        """Forget queued changes answered more than 30 days ago (run daily)."""
        from app.services.sync import purge_old_requests

        removed = purge_old_requests()
        db.session.commit()
        print(f"Removed {removed} remembered change(s) older than 30 days.")

    @app.cli.command("send-reminders")
    def send_reminders():
        """Visit reminders for tomorrow, "book the repair" reminders and follow-ups (run daily)."""
        from app.services.booking import send_reminders as run

        sent = run()
        db.session.commit()
        print(
            f"Sent {sent['visit_reminders']} visit reminder(s), {sent['repair_reminders']} repair reminder(s) "
            f"and {sent['follow_ups']} follow-up(s)."
        )

    @app.cli.command("send-service-due")
    def send_service_due():
        """Planned maintenance coming due: its job, and the reminders (run daily)."""
        from app.services.equipment import send_due_reminders

        sent = send_due_reminders()
        db.session.commit()
        print(f"Created {sent['maintenance_jobs']} maintenance job(s) and sent {sent['service_due_reminders']} service-due reminder(s).")

    @app.cli.command("renew-plans")
    def renew_plans():
        """Charge saved cards for plans ending within a day, and remind managers of trials and
        plans ending soon (run daily)."""
        from app.services.billing import renew_due

        done = renew_due()
        print(f"Renewed {done['charged']} plan(s); {done['failed']} payment(s) failed; sent {done['reminded']} reminder(s).")

    @app.cli.command("daily")
    def daily():
        """Everything the daily run does (clean-up, reminders, maintenance jobs, plan renewals,
        expired demos, deletions due): the same as /api/cron/daily. Run once a day."""
        import json

        from app.routes.maintenance import run_daily

        removed = run_daily()
        print(json.dumps(removed, indent=2))
        if removed.get("failed"):
            sys.exit(1)

    @app.cli.command("purge-activity")
    def purge_activity():
        """Delete activity log entries older than 12 months (run daily)."""
        from app.services.audit import purge_old_events

        removed = purge_old_events()
        db.session.commit()
        print(f"Removed {removed} activity log entr(ies).")

    if app.config["TEST_OUTBOX"]:

        @app.get("/api/test/outbox")
        def test_outbox():
            """The emails written to the log, newest first, so the browser tests can open their links."""
            from app.services.email import mailer

            messages = reversed(getattr(mailer(), "outbox", []))
            return {"emails": [{"to": m["To"], "subject": m["Subject"], "text": m.get_body(("plain",)).get_content()} for m in messages]}

    register_error_handlers(app)
    # Branch managers' requests only ever see their branch (app/services/branches.py).
    from app.services.branches import install as install_branches

    install_branches()
    if not app.config.get("TESTING") and not app.config["IS_PRODUCTION"]:
        check_schema(app)

    @app.get("/api/health")
    def health():
        """For the host's health check: the app answers and its database does (503 if not)."""
        try:
            db.session.execute(text("select 1"))
            database = "ok"
        except Exception:
            db.session.rollback()
            app.logger.exception("Health check: the database didn't answer")
            database = "unreachable"
        status = 200 if database == "ok" else 503
        return {"status": "ok" if status == 200 else "error", "database": database, "version": app.config["VERSION"]}, status

    @app.get("/.well-known/security.txt")
    def security_txt():
        """RFC 9116: who to tell about a security problem. Only when the owner has set a contact."""
        contact = app.config["SECURITY_CONTACT"]
        if not contact:
            abort(404)
        if not contact.startswith(("mailto:", "https://")):
            contact = f"mailto:{contact}"
        expires = (datetime.now(timezone.utc) + timedelta(days=180)).strftime("%Y-%m-%dT00:00:00Z")
        body = f"Contact: {contact}\nExpires: {expires}\nPreferred-Languages: en, sw\n"
        return app.response_class(body, mimetype="text/plain")

    register_frontend(app)

    @app.after_request
    def never_cache_api_data(response):
        # Personal data stays out of the browser's cache. That also keeps a browser that is offline
        # (Firefox serves its cache then) from passing an old answer off as the server's: the
        # technician's app keeps its own copy (frontend/src/offline).
        if response.mimetype == "application/json" and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        # Every answer: no guessing file types, no framing by other sites, no full addresses sent
        # to other sites; and in production, HTTPS only from the first visit on.
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        # The content policy is for pages. (A PDF carrying one can't be shown by some browsers' viewers.)
        if response.mimetype == "text/html":
            response.headers.setdefault("Content-Security-Policy", content_security_policy(app.config))
        if app.config["IS_PRODUCTION"]:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    return app


def check_schema(app):
    """Stop early with a clear message when the database predates migrations."""
    with app.app_context():
        tables = set(inspect(db.engine).get_table_names())
    if tables and "alembic_version" not in tables:
        raise RuntimeError(
            "This database was created by an older version of MechanicPro without migrations. "
            "For local development, delete backend/instance/mechanic_pro.db and run `python seed.py` again."
        )
    if not tables:
        app.logger.warning("Database is empty. Run `flask --app run.py db upgrade` (or `python seed.py` locally).")


def register_error_handlers(app):
    from app.i18n import N_, _
    from app.utils.validation import ValidationError

    # Werkzeug's own error texts are long and English-only; the common ones get a short, translated text.
    http_messages = {401: N_("Please sign in to continue."), 403: N_("Forbidden"), 404: N_("Not found.")}

    @app.errorhandler(ValidationError)
    def validation_error(error):
        db.session.rollback()
        return jsonify(error=error.message, **error.extra), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        message = http_messages.get(error.code)
        return jsonify(error=_(message) if message else error.description), error.code

    @app.errorhandler(Exception)
    def unexpected_error(error):
        db.session.rollback()
        app.logger.exception("Unhandled error on %s %s", request.method, request.path)
        return jsonify(error=_("Something went wrong. Please try again.")), 500

    @jwt.expired_token_loader
    def expired(_header, _payload):
        return jsonify(error=_("Your session has expired. Please sign in again.")), 401

    @jwt.invalid_token_loader
    def invalid(reason):
        return jsonify(error=_("Invalid session. Please sign in again.")), 401

    @jwt.unauthorized_loader
    def missing(reason):
        return jsonify(error=_("Please sign in to continue.")), 401
