"""Security models for persistent rate-limiting."""

from extensions import db


class RateLimitAttempt(db.Model):
    """Persistent sliding-window rate-limit attempt record (survives server restarts)."""

    __tablename__ = 'rate_limit_attempts'

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(255), nullable=False, index=True)
    created_at = db.Column(db.Float, nullable=False, index=True)

    def __repr__(self):
        return f'<RateLimitAttempt {self.key} @ {self.created_at}>'
