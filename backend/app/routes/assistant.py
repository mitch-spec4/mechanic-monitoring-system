"""The AI assistant: managers switch it on and see the month's use; managers and technicians ask
questions about a job they can see."""
from flask import Blueprint, current_app, jsonify

from app import db
from app.models.company import Company
from app.routes.worksheet import load_job
from app.services import assistant
from app.utils.auth import current_user, limited, roles
from app.utils.validation import ValidationError, json_body, text
from app.i18n import _

bp = Blueprint("assistant", __name__)


def settings_out(company):
    config = current_app.config
    return {
        "configured": bool(config["ANTHROPIC_API_KEY"]),
        "enabled": company.ai_enabled,
        "used": assistant.used_this_month(company.id),
        "cap": config["AI_COMPANY_MONTHLY_CAP"],
    }


@bp.get("")
@roles("boss")
def get_settings():
    return jsonify(assistant=settings_out(db.session.get(Company, current_user().company_id)))


@bp.patch("")
@roles("boss")
def set_settings():
    """{enabled}: whether technicians and managers can ask the assistant about a job."""
    data = json_body()
    if not isinstance(data.get("enabled"), bool):
        raise ValidationError(_("{label} must be one of: {options}", label="enabled", options="true, false"))
    company = db.session.get(Company, current_user().company_id)
    company.ai_enabled = data["enabled"]
    db.session.commit()
    return jsonify(assistant=settings_out(company))


@bp.post("/jobs/<int:jid>")
@roles("boss", "mechanic")
@limited("assistant", "AI_RATE_LIMIT")
def ask(jid):
    """{question}: a short answer about the job."""
    user = current_user()
    if not assistant.available(db.session.get(Company, user.company_id)):
        raise ValidationError(_("The assistant is not switched on for your company."), 403)
    job = load_job(jid)
    question = text(json_body(), "question", "Question", required=True, max_length=current_app.config["AI_MAX_QUESTION_CHARS"])
    return jsonify(**assistant.ask(job, user, question))
