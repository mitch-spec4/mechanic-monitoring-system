from functools import wraps

from flask import g, jsonify
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request

from app import db
from app.models.user import User
from app.services import rate_limit, two_factor
from app.i18n import _
from app.utils.validation import ValidationError

CUSTOMER_PERMISSIONS = ("billing", "approve", "request")


def SUSPENDED_MESSAGE():
    return _("This company's account is suspended. Contact support.")


def company_suspended(user):
    """Whether the user's company was suspended by the platform's owners. The owners themselves are never locked out."""
    from app.models.company import Company

    if user.is_platform_admin:
        return False
    company = db.session.get(Company, user.company_id)
    return bool(company and company.suspended_at)


def platform_admin(fn):
    """A route for the platform's owners only: a signed-in manager flagged by the server command."""

    @roles("boss")
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not current_user().is_platform_admin:
            return jsonify(error=_("Forbidden")), 403
        return fn(*args, **kwargs)

    return wrapped


def require_permission(user, key):
    """A customer's contact may be limited by the service company: see and pay quotes and invoices
    (billing), approve quotes (approve), ask for service (request). Everyone else is unaffected."""
    if user.role == "customer" and not (user.customer_permissions or {}).get(key, True):
        raise ValidationError(_("You don't have permission for this. Ask the service company to allow it."), 403)


def limited(bucket, setting):
    """Under @roles: a cap per signed-in person on something costly (uploads, PDFs, mail). The
    limits are settings with defaults, so a deployment can tighten or relax them; over the cap the
    answer is 429. Counted before the work is done, so a failing request counts too."""

    def deco(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            key = f"{bucket}:{g.user.id}"
            rate_limit.check(key, setting=setting)
            rate_limit.record(key)
            return fn(*args, **kwargs)

        return wrapped

    return deco


def roles(*allowed, before_two_factor=False):
    """Require a valid access token for a user who still exists with one of the allowed roles.

    The user is re-read from the database on every request, so deleted accounts, role or
    company changes, and password changes take effect immediately instead of when the token expires.

    Someone who still has to set up two-step sign-in can only reach routes marked
    before_two_factor (their profile, the setup itself, signing out).
    """

    def deco(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            verify_jwt_in_request()
            user = db.session.get(User, int(get_jwt_identity()))
            claims = get_jwt()
            if (
                not user
                or user.role != claims.get("role")
                or user.company_id != claims.get("company_id")
                or user.customer_id != claims.get("customer_id")
                or user.token_version != claims.get("tv")
                or user.removed_at is not None
            ):
                return jsonify(error=_("Your account has changed. Please sign in again.")), 401
            if user.role not in allowed:
                return jsonify(error=_("Forbidden")), 403
            if company_suspended(user):
                return jsonify(error=SUSPENDED_MESSAGE(), suspended=True), 403
            if not before_two_factor and two_factor.needs_setup(user):
                return jsonify(error=_("Set up two-step sign-in to continue."), two_factor_setup=True), 403
            g.user = user
            # Branch managers see their branch only, and can't change company-wide settings.
            from app.services.branches import check_request

            check_request(user)
            return fn(*args, **kwargs)

        return wrapped

    return deco


def current_user() -> User:
    return g.user
