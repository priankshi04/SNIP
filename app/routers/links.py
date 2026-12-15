from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.database.connection import get_db
from app.core.dependencies import get_current_user
from fastapi.responses import Response

from app.services.qr_service import get_or_create_qr_image
from app.models.user import User

from app.schemas.link import (
    LinkCreateRequest,
    LinkUpdateRequest,
    LinkResponse,
    LinkShareCreateRequest,
    LinkShareResponse
)

from app.services.link_service import (
    create_link,
    get_workspace_links,
    get_link_by_id,
    update_link,
    create_link_share,
    remove_link_share
)

from html import escape
import io
import qrcode

from fastapi.responses import StreamingResponse
from app.core.config import settings
from fastapi import Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session
from app.models.link import Link
from app.database.connection import get_db

redirect_router = APIRouter()
router = APIRouter(
    prefix="/links",
    tags=["Links"]
)


@router.post(
    "",
    response_model=LinkResponse,
    status_code=status.HTTP_201_CREATED
)

def create_new_link(
    request: LinkCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    print("POST /links endpoint reached")
    print("CREATE LINK SERVICE REACHED")
    print("USER ROLE:", repr(current_user.role))
    return create_link(
        db=db,
        current_user=current_user,
        workspace_id=request.workspace_id,
        destination_url=str(request.destination_url),
        custom_alias=request.custom_alias
    )


@router.get(
    "/workspace/{workspace_id}",
    response_model=list[LinkResponse]
)
def list_workspace_links(
    workspace_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    return get_workspace_links(
        db=db,
        current_user=current_user,
        workspace_id=workspace_id
    )


@router.get(
    "/{link_id}",
    response_model=LinkResponse
)
def retrieve_link(
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):


    return get_link_by_id(
        db=db,
        current_user=current_user,
        link_id=link_id
    )


@redirect_router.api_route(
    "/{short_code}",
    methods=["GET", "HEAD"],
    include_in_schema=False
)
def redirect_short_link(
    short_code: str,
    request: Request,
    db: Session = Depends(get_db)
):
    # Check whether this is a preview request.
    is_preview = short_code.endswith("+")

    if is_preview:
        short_code = short_code[:-1]

    # Use the restricted PostgreSQL SECURITY DEFINER function.
    result = db.execute(
        text("""
            SELECT
                short_code,
                destination_url,
                deleted_at
            FROM public.lookup_public_link(:short_code)
        """),
        {"short_code": short_code}
    ).mappings().first()

    # Unknown short code.
    if not result:
        raise HTTPException(
            status_code=404,
            detail="Short link not found."
        )

    # Soft-deleted link.
    if result["deleted_at"] is not None:
        raise HTTPException(
            status_code=410,
            detail="This short link has been deleted."
        )

    destination_url = result["destination_url"]

    # Preview request.
    if is_preview:
        safe_url = escape(destination_url, quote=True)

        return HTMLResponse(
            content=f"""
            <!DOCTYPE html>
            <html>
                <head>
                    <title>Link Preview</title>
                </head>
                <body>
                    <h2>Short Link Preview</h2>
                    <p>Destination:</p>
                    <a href="{safe_url}">{safe_url}</a>
                </body>
            </html>
            """
        )

    # Public redirect.
    return RedirectResponse(
        url=destination_url,
        status_code=302
    )


@router.patch(
    "/{link_id}",
    response_model=LinkResponse
)
def update_existing_link(link_id: UUID,request: LinkUpdateRequest,db: Session = Depends(get_db),current_user: User = Depends(get_current_user)):
    return update_link(
        db=db,
        current_user=current_user,
        link_id=link_id,
        destination_url=str(request.destination_url)
    )

@router.post(
    "/{link_id}/shares",response_model=LinkShareResponse,status_code=status.HTTP_201_CREATED)
def share_link(link_id: UUID,request: LinkShareCreateRequest,db: Session = Depends(get_db),current_user: User = Depends(get_current_user)):

    return create_link_share(db=db,current_user=current_user,link_id=link_id,recipient_user_id=request.user_id,expires_at=request.expires_at)


@router.delete("/{link_id}/shares/{user_id}",status_code=status.HTTP_204_NO_CONTENT)
def delete_link_share(link_id: UUID,user_id: UUID,db: Session = Depends(get_db),current_user: User = Depends(get_current_user)):

    remove_link_share(
        db=db,
        current_user=current_user,
        link_id=link_id,
        recipient_user_id=user_id
    )

    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.get("/{link_id}/qr")
def get_link_qr(link_id: UUID,db: Session = Depends(get_db),current_user: User = Depends(get_current_user)):

    # Existing authorization logic.
    link = get_link_by_id(
        db=db,
        current_user=current_user,
        link_id=link_id
    )

    # Retrieve existing QR or generate and store it.
    image_data = get_or_create_qr_image(link)

    return Response(
        content=image_data,
        media_type="image/png",
        headers={
            "Content-Disposition": "inline; filename=link-qr.png"
        }
    )