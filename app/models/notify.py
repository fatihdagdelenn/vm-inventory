"""Notifications (phase 179): where to send, what to send, what is going on.

NotifyChannel  a destination (e-mail, Telegram, Matrix, Slack-compatible,
               Teams, webhook); its settings are one Fernet-encrypted JSON.
NotifyRule     an event + filters + the channels it goes to.
NotifyAlert    a condition that is (or was) true for one object - remembered
               so that it is reported once, repeated on purpose and closed.
NotifyMessage  the outbox: every message per channel, kept until delivered.
"""
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String, Text

from ..database import Base


class NotifyChannel(Base):
    __tablename__ = "notify_channels"

    id = Column(Integer, primary_key=True)
    name = Column(String(80), nullable=False)
    type = Column(String(16), nullable=False)      # see services/notify_senders.TYPES
    enabled = Column(Boolean, default=True)
    config_encrypted = Column(Text)
    quiet_from = Column(String(5))                 # "22:00"; only critical messages pass
    quiet_to = Column(String(5))
    last_ok_at = Column(DateTime)
    last_error = Column(Text)                      # None = the last delivery worked
    last_error_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)


class NotifyRule(Base):
    __tablename__ = "notify_rules"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    event = Column(String(32), nullable=False)     # see services/notify_events.EVENTS
    enabled = Column(Boolean, default=True)
    params_json = Column(Text)                     # {"pct": 85, ...}
    clusters = Column(Text)                        # comma list; empty = every visible cluster
    exclude = Column(Text)                         # comma list of name patterns (iso-*)
    channels_json = Column(Text)                   # [channel ids]
    repeat_hours = Column(Integer, default=0)      # 0 = tell once
    send_resolved = Column(Boolean, default=True)
    cursor = Column(Integer, default=0)            # last change_history id seen (history events)
    last_day = Column(String(10))                  # daily summary: local date already sent
    created_at = Column(DateTime, default=datetime.utcnow)


class NotifyAlert(Base):
    __tablename__ = "notify_alerts"
    __table_args__ = (Index("ix_notify_alert_rule_key", "rule_id", "key"),)

    id = Column(Integer, primary_key=True)
    rule_id = Column(Integer, index=True, nullable=False)
    key = Column(String(255), nullable=False)      # stable identity of the object
    text = Column(Text)
    path = Column(String(400))                     # page inside the application
    severity = Column(String(10))                  # info | warning | critical
    first_seen = Column(DateTime, default=datetime.utcnow)
    last_seen = Column(DateTime, default=datetime.utcnow)
    last_sent = Column(DateTime)
    resolved_at = Column(DateTime, index=True)     # None = open


class NotifyMessage(Base):
    __tablename__ = "notify_messages"
    __table_args__ = (Index("ix_notify_message_due", "status", "next_try"),)

    id = Column(Integer, primary_key=True)
    uid = Column(String(40))                       # random; receivers de-duplicate retries by it
    channel_id = Column(Integer, index=True, nullable=False)
    channel_name = Column(String(80))
    rule_name = Column(String(120))
    severity = Column(String(10))
    title = Column(String(255))
    body_json = Column(Text)                       # channel-neutral message
    status = Column(String(10), default="queued")  # queued | sent | failed
    attempts = Column(Integer, default=0)
    next_try = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    sent_at = Column(DateTime)
    error = Column(Text)
