from fastapi import APIRouter, HTTPException
from pydantic import EmailStr
from app.services.email_service import send_email

router = APIRouter(
    prefix="/test",
    tags=["SMTP Testing"]
)


@router.post("/send-email")
def test_send_email(recipient: EmailStr):

    try:
        send_email(recipient=str(recipient),
                   subject="SNIP SMTP Test",
            body="""
Hello!

This is a test email from SNIP.

If you received this email, your SMTP configuration is working.

Regards,
SNIP Team
"""
        )

        return {
            "success": True,
            "message": "Test email sent successfully."
        }

    except RuntimeError as exc:
        raise HTTPException(status_code=500,detail=str(exc))
