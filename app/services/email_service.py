import smtplib

from email.message import EmailMessage

from app.core.config import settings




def send_email(recipient: str, subject: str, body: str):
    message = EmailMessage()

    message["Subject"] = subject
    message["From"] = (
        f"{settings.SMTP_FROM_NAME} "
        f"<{settings.SMTP_FROM_EMAIL}>"
    )
    message["To"] = recipient

    message.set_content(body)

    try:
        with smtplib.SMTP(
            settings.SMTP_HOST,
            settings.SMTP_PORT,
            timeout=30
        ) as server:

            server.ehlo()

            if settings.SMTP_USE_TLS:
                server.starttls()
                server.ehlo()

            # Authenticate only when credentials are configured.
            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                server.login(
                    settings.SMTP_USERNAME,
                    settings.SMTP_PASSWORD
                )

            server.send_message(message)

    except (smtplib.SMTPException, OSError) as exc:
        raise RuntimeError(
            f"Unable to send email: {exc}"
        ) from exc




def send_otp_email(
    recipient: str,
    otp: str,
    purpose: str
):
    subject = "Your SNIP verification code"

    body = f"""
Hello,

Your SNIP verification code is:

{otp}

Purpose: {purpose}

This code is valid for a limited time.

If you did not request this code, please ignore this email.

Regards,
SNIP Security Team
"""

    send_email(recipient, subject, body)


def send_magic_link_email(recipient: str,link: str,purpose: str="USER_INVITATION"):
    subject = "Your SNIP secure link"

    body = f"""
Hello,

Use the following secure link:

{link}

Purpose: {purpose}

This link is valid for a limited time and can only be used once.

If you did not request this link, please ignore this email.

Regards,
SNIP Security Team
"""

    send_email(recipient, subject, body)


#Workspace invitation email
def send_invitation_email(recipient: str,invitation_link: str,workspace_name: str):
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

    send_email(recipient, subject, body)
#email verification link
def send_verification_email(recipient: str,verification_link: str):
    subject = "Verify your SNIP email address"

    body = f"""
Hello,

Please verify your email address by using the link below:

{verification_link}

If you did not create this account, please ignore this email.

Regards,
SNIP Security Team
"""

    send_email(
        recipient=recipient,
        subject=subject,
        body=body
    )