from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.connection import get_db

from app.schemas.invitation import (
    AcceptInvitationRequest,
    VerifyInvitationRequest
)

from app.services.invitation_service import (
    accept_invitation,
    verify_invitation
)


router = APIRouter(
    prefix="/invitations",
    tags=["Invitations"]
)


# Verify the invitation email.
@router.post("/verify")
def verify_invitation_endpoint(request: VerifyInvitationRequest,db: Session = Depends(get_db)):
    return verify_invitation(db=db,raw_token=request.token)


# Set password and accept the invitation.
@router.post("/accept")
def accept_invitation_endpoint(request: AcceptInvitationRequest,db: Session = Depends(get_db)):
    return accept_invitation(db=db,raw_token=request.token,new_password=request.new_password)
