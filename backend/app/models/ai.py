from app import db
from app.utils.time import utcnow


class AiUsage(db.Model):
    """One question to the AI assistant: who asked, about which job, how much it used, and the
    answer (kept so the same question about the same job is not paid for twice). `cached` rows
    cost nothing and don't count against the monthly caps."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=False, index=True)
    # SHA-256 of the job's context and the question: same hash, same answer.
    key = db.Column(db.String(64), nullable=False, index=True)
    answer = db.Column(db.Text, nullable=False)
    cached = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    input_tokens = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    output_tokens = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
