import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from app.core.config import settings

logger = logging.getLogger("SNIP.email")

# FR-N3: security mail (codes, reset and verification links) is priority 9, everything else 5,
# digests and report mail 1. RabbitMQ delivers higher priorities first.
PRIORITY_SECURITY = 9
PRIORITY_NORMAL = 5
PRIORITY_BULK = 1

TEMPLATE_PRIORITY = {
    "otp": PRIORITY_SECURITY,
    "verification_link": PRIORITY_SECURITY,
    "magic_link": PRIORITY_NORMAL,        # raised to 9 for password-reset links, see send_magic_link_email
    "invite": PRIORITY_NORMAL,
    "workspace_invitation": PRIORITY_NORMAL,
    "link_shared": PRIORITY_NORMAL,
    "link_spike": PRIORITY_NORMAL,
    "report_ready": PRIORITY_BULK,        # FR-N3: digests and report emails never wait in front of an OTP
}
# A failed code or reset link is not retried from the Email log: the user must ask for a new one (FR-EM6).
SECURITY_TEMPLATES = {"otp", "verification_link"}


def is_retryable(template: str, context: dict) -> bool:
    #Only ordinary mail (invites) can be re-sent from the Email log, and only those keep their message.
    if template in SECURITY_TEMPLATES:
        return False
    return not str(context.get("purpose", "")).startswith("PASSWORD_RESET")


def build_message(recipient: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>"
    message["To"] = recipient
    message.set_content(body)
    return message


def smtp_deliver(recipient: str, subject: str, body: str) -> None:
    #Send one message over SMTP (Mailpit in development) with a 10 s timeout.
    #Raises the original smtplib / OSError exception so the worker can tell 4xx from 5xx.
    message = build_message(recipient, subject, body)
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.EMAIL_SMTP_TIMEOUT) as server:
        server.ehlo()
        if settings.SMTP_USE_TLS:
            server.starttls()
            server.ehlo()
        # Authenticate only when credentials are configured.
        if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
            server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        server.send_message(message)


def send_email(recipient: str, subject: str, body: str):
    #Immediate send, no queue. Used only by the SMTP test endpoint; the app itself uses enqueue_email.
    try:
        smtp_deliver(recipient, subject, body)
    except (smtplib.SMTPException, OSError) as exc:
        raise RuntimeError(f"Unable to send email: {exc}") from exc


def enqueue_email(template: str, recipient: str, context: dict, priority: int | None = None,
                  company_id=None, event_id: str | None = None) -> dict:
    """
    Put an email on ``email.send`` (publisher confirms). The email worker renders the template and
    sends it. If RabbitMQ is unreachable the command is stored in the outbox table and published
    by the relay as soon as the broker is back, so an invite or a code is never silently lost.
    Raises RuntimeError only when both the broker and the database refuse it.
    """
    from app.messaging.envelope import make_envelope
    from app.messaging.publisher import EMAIL_TASK, publish_to_queue
    from app.messaging.topology import EMAIL_QUEUE

    if priority is None:
        priority = TEMPLATE_PRIORITY.get(template, PRIORITY_NORMAL)
    # A caller that can be re-run (a notification handler) passes a stable event_id, so a repeated attempt
    # produces the same email id and the email worker's idempotency drops the duplicate.
    envelope = make_envelope("email.send", company_id, {
        "to": recipient.lower(), "template": template, "context": context, "priority": priority,
    }, event_id=event_id)
    try:
        publish_to_queue(EMAIL_TASK, EMAIL_QUEUE, envelope, priority=priority)
    except Exception as exc:
        logger.warning("broker unreachable for email %s (%s); storing it in the outbox", envelope["event_id"],
                       type(exc).__name__)
        try:
            from app.database.connection import SessionLocal
            from sqlalchemy import text
            import json

            db = SessionLocal()
            try:
                db.execute(
                    text("INSERT INTO public.outbox (event_id, type, payload, priority) "
                         "VALUES (:e, 'email.send', CAST(:p AS jsonb), :prio)"),
                    {"e": envelope["event_id"], "p": json.dumps(envelope, default=str), "prio": priority},
                )
                db.commit()
            finally:
                db.close()
        except Exception as db_exc:
            raise RuntimeError(f"Unable to queue email: {db_exc}") from db_exc
    return envelope


def render_email(template: str, recipient: str, context: dict) -> tuple[str, str]:
    #Server-side template rendering (FR-EM1). Returns (subject, body).
    renderer = _RENDERERS.get(template)
    if renderer is None:
        raise ValueError(f"unknown email template: {template}")
    return renderer(recipient, context)


_OTP_COPY = {
    "EMAIL_VERIFICATION": (
        "Your Snip verification code",
        "use this code to verify your email and finish setting up your workspace.",
        "Didn't try to sign up? Ignore this email - nothing is created without the code.",
    ),
    "EMAIL_LOGIN": (
        "Your Snip sign-in code",
        "use this code to sign in to Snip.",
        "Didn't try to sign in? Ignore this email and consider changing your password.",
    ),
    "PASSWORD_RESET_OTP": (
        "Your Snip password reset code",
        "use this code to reset your Snip password.",
        "Didn't ask for this? Your password has not changed and you can ignore this email.",
    ),
}


def _plain_expiry(expires_at: datetime) -> str:
    return expires_at.astimezone(timezone.utc).strftime("%a %d %b %Y, %H:%M UTC")


def send_otp_email(recipient: str, otp: str, purpose: str, expires_in_minutes: int = 10, company_id=None):
    enqueue_email("otp", recipient, {"otp": otp, "purpose": purpose, "expires_in_minutes": expires_in_minutes},
                  company_id=company_id)


def _render_otp(recipient: str, ctx: dict) -> tuple[str, str]:
    otp, purpose, expires_in_minutes = ctx["otp"], ctx["purpose"], ctx.get("expires_in_minutes", 10)
    # PASSWORD_RESET / PASSWORD_RESET_OTP are the same template.
    key = "PASSWORD_RESET_OTP" if purpose.startswith("PASSWORD_RESET") else purpose
    title, action, ignore = _OTP_COPY.get(
        key, ("Your Snip verification code", "use this code to continue.", "If you did not request this, ignore this email.")
    )

    subject = f"{otp} is your Snip verification code"
    if key == "PASSWORD_RESET_OTP":
        subject = f"Your Snip password reset code: {otp}"

    body = f"""{title}

Hi, {action}

{otp}

It expires in {expires_in_minutes} minutes and works once. After 5 wrong tries the
code is cancelled and you need a new one. Never share this code - Snip staff
will never ask you for it.

{ignore}

Sent to {recipient} because someone entered this address on Snip.
Snip · Chennai, India
"""

    return subject, body


def send_magic_link_email(recipient: str, link: str, purpose: str = "USER_INVITATION",
                          expires_in: str | None = None, company_id=None):
    priority = PRIORITY_SECURITY if purpose.startswith("PASSWORD_RESET") else PRIORITY_NORMAL
    enqueue_email("magic_link", recipient, {"link": link, "purpose": purpose, "expires_in": expires_in},
                  priority=priority, company_id=company_id)


def _render_magic_link(recipient: str, ctx: dict) -> tuple[str, str]:
    link, purpose, expires_in = ctx["link"], ctx.get("purpose", "USER_INVITATION"), ctx.get("expires_in")
    if purpose.startswith("PASSWORD_RESET"):
        subject = "Reset your Snip password"
        intro = "Use the link below to choose a new password for your Snip account."
        expiry = expires_in or "30 minutes"
        ignore = (
            "Didn't ask for this? Ignore this email - your password stays the same. "
            "After you reset it you'll be signed out on your other devices."
        )
    else:
        subject = "Your Snip secure link"
        intro = "Use the following secure link."
        expiry = expires_in or "a limited time"
        ignore = "If you did not request this link, please ignore this email."

    body = f"""{intro}

{link}

This link expires in {expiry} and works once. Asking for another link cancels this one.
If the button or link does not work, paste the address above into your browser.

{ignore}

Sent to {recipient}.
Snip · Chennai, India
"""

    return subject, body


_ROLE_BLURB = {
    "COORDINATOR": "You can create workspaces, add people to them and manage every link in them.",
    "MEMBER": "You can create links and edit or delete your own.",
    "VIEWER": "You can see links and their stats. You can't create or change anything.",
}


def send_invite_email(
    recipient: str,
    link: str,
    first_name: str,
    inviter_name: str,
    company: str,
    role: str,
    expires_at: datetime,
    note: str | None = None,
    company_id=None,
):
    """Invite magic-link email (template user.invite_magic_link)."""
    enqueue_email("invite", recipient, {
        "link": link, "first_name": first_name, "inviter_name": inviter_name, "company": company,
        "role": role, "expires_at": expires_at.astimezone(timezone.utc).isoformat(), "note": note,
    }, company_id=company_id)


def _render_invite(recipient: str, ctx: dict) -> tuple[str, str]:
    link, first_name, inviter_name = ctx["link"], ctx["first_name"], ctx["inviter_name"]
    company, role, note = ctx["company"], ctx["role"], ctx.get("note")
    expires_at = datetime.fromisoformat(ctx["expires_at"])
    # Header-injection guard: names go into the subject line.
    safe = lambda v: " ".join(str(v).split())[:120]
    subject = f"{safe(inviter_name)} invited you to {safe(company)} on Snip"
    note_block = ""
    if note and note.strip():
        note_block = (
            f"\nA note from {safe(inviter_name)}:\n"
            f"\"{note.strip()}\"\n"
        )

    body = f"""You're invited to {safe(company)}

Hi {safe(first_name).split(' ')[0]}, {safe(inviter_name)} added you to the {safe(company)} workspace on Snip,
where your team creates and tracks short links.

Role: {role.title()}. {_ROLE_BLURB.get(role, "")}
You'll sign in with {recipient}.
{note_block}
Accept the invite and set your password:
{link}

This link works once and expires on {_plain_expiry(expires_at)}.
If it is expired or already used, ask {safe(inviter_name)} for a new invite.
Not expecting this? Ignore this email - no account is active until you set a password.

Sent to {recipient} because {safe(inviter_name)} added you to {safe(company)}.
Snip · Chennai, India
"""

    return subject, body


#Workspace invitation email
def send_invitation_email(recipient: str, invitation_link: str, workspace_name: str, company_id=None):
    enqueue_email("workspace_invitation", recipient,
                  {"invitation_link": invitation_link, "workspace_name": workspace_name}, company_id=company_id)


def _render_link_shared(recipient: str, ctx: dict) -> tuple[str, str]:
    sharer = " ".join(str(ctx["shared_by_name"]).split())[:120]
    label = ctx.get("title") or f"snip.to/{ctx['short_code']}"
    ends = ctx.get("ends_at")
    ends_line = f"\nThis access ends on {_plain_expiry(datetime.fromisoformat(ends))}.\n" if ends else ""
    subject = f"{sharer} shared a link with you on Snip"
    body = f"""{sharer} shared a link with you

Hi, {sharer} gave you view access to:

{label}
snip.to/{ctx['short_code']}
{ends_line}
Open it from "Shared with me" after you sign in:
{ctx['open_url']}

You can turn these emails off under Notifications > Preferences.

Sent to {recipient}.
Snip · Chennai, India
"""
    return subject, body


def send_link_shared_email(recipient: str, context: dict, company_id=None, event_id: str | None = None):
    enqueue_email("link_shared", recipient, context, company_id=company_id, event_id=event_id)


def _render_link_spike(recipient: str, ctx: dict) -> tuple[str, str]:
    code = ctx["short_code"]
    if ctx["reason"] == "limit":
        subject = f"snip.to/{code} hit the clicks-per-minute limit"
        what = (f"snip.to/{code} reached {ctx['per_minute']:,} clicks in a minute, the most one short link may take. "
                "Some visitors were shown \"Too many requests\".")
    else:
        subject = f"snip.to/{code} is getting unusual traffic"
        what = (f"snip.to/{code} had {ctx['per_minute']:,} clicks in the last minute, about {ctx['times_normal']}x its normal "
                f"rate (normally around {ctx['normal_per_minute']} a minute).")
    body = f"""{subject}

{what}

Look at it here:
{ctx['open_url']}

You can turn these emails off under Notifications > Preferences.

Sent to {recipient}.
Snip · Chennai, India
"""
    return subject, body


def send_link_spike_email(recipient: str, context: dict, company_id=None, event_id: str | None = None):
    enqueue_email("link_spike", recipient, context, company_id=company_id, event_id=event_id)


def _render_report_ready(recipient: str, ctx: dict) -> tuple[str, str]:
    name = " ".join(str(ctx["file_name"]).split())[:160]
    subject = "Your Snip report is ready"
    body = f"""Your report is ready

{name}

Download it from Reports after you sign in (the file is kept for {ctx['valid_days']} days, until {ctx['expires_on']}):
{ctx['open_url']}

You can turn these emails off under Notifications > Preferences.

Sent to {recipient}.
Snip · Chennai, India
"""
    return subject, body


def send_report_ready_email(recipient: str, context: dict, company_id=None, event_id: str | None = None):
    enqueue_email("report_ready", recipient, context, company_id=company_id, event_id=event_id)


def _render_workspace_invitation(recipient: str, ctx: dict) -> tuple[str, str]:
    invitation_link, workspace_name = ctx["invitation_link"], ctx["workspace_name"]
    subject = f"Invitation to join {workspace_name} on SNIP"

    body = f"""
Hello,

You have been invited to join:

{workspace_name}

Accept your invitation using the link below:

{invitation_link}

This invitation expires according to the configured invitation validity period.

Regards,
SNIP Team
"""

    return subject, body


# email verification link
def send_verification_email(recipient: str, verification_link: str, company_id=None):
    enqueue_email("verification_link", recipient, {"verification_link": verification_link}, company_id=company_id)


def _render_verification_link(recipient: str, ctx: dict) -> tuple[str, str]:
    verification_link = ctx["verification_link"]
    subject = "Verify your SNIP email address"

    body = f"""
Hello,

Please verify your email address by using the link below:

{verification_link}

If you did not create this account, please ignore this email.

Regards,
SNIP Security Team
"""

    return subject, body


_RENDERERS = {
    "otp": _render_otp,
    "magic_link": _render_magic_link,
    "invite": _render_invite,
    "workspace_invitation": _render_workspace_invitation,
    "link_shared": _render_link_shared,
    "report_ready": _render_report_ready,
    "link_spike": _render_link_spike,
    "verification_link": _render_verification_link,
}
