from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session

from sqlalchemy import text
from app.core.config import settings
from app.core.session_cookies import SessionCookieMiddleware
from app.database.connection import get_db

from app.routers.auth import router as auth_router
from app.routers.admin_users import router as admin_users_router

from app.routers.admin_audit import router as admin_audit_router
from app.routers.admin_email_log import router as admin_email_log_router
from app.routers.notifications import router as notifications_router
from app.routers.reports import router as reports_router
from app.routers.admin_health import router as admin_health_router

from app.routers import otp

from app.routers import password_reset
from app.routers import invitation
from starlette.middleware.sessions import SessionMiddleware
from app.routers import google_oauth, workspace
from app.routers.links import router as links_router
from app.routers.links import redirect_router

from fastapi import Request
from fastapi.responses import JSONResponse

app = FastAPI(title=settings.APP_NAME,description="SNIP Backend API",version="1.0.0")
app.add_middleware(SessionCookieMiddleware)      # HttpOnly session cookies for the web client (core/session_cookies.py)
app.add_middleware(SessionMiddleware,secret_key=settings.SESSION_SECRET_KEY,session_cookie="snip_oauth_session",
    max_age=600,
    same_site="lax",
    https_only=False
)  # used during google signin

app.include_router(auth_router)
app.include_router(workspace.router)
app.include_router(admin_users_router)
app.include_router(admin_audit_router)
app.include_router(admin_email_log_router)
app.include_router(notifications_router)
app.include_router(reports_router)
app.include_router(admin_health_router)
app.include_router(otp.router)
app.include_router(password_reset.router)
app.include_router(invitation.router)
app.include_router(google_oauth.router)
app.include_router(links_router)
app.include_router(redirect_router)

@app.get("/")
def root():

    return {
        "message": "Welcome to SNIP Backend",
        "status": "Running"
    }


@app.get("/health/db")
def check_database(db: Session = Depends(get_db)):

    try:

        db.execute(text("SELECT 1"))

        return {
            "message": "Database connection successful",
            "database": "PostgreSQL",
            "status": "Connected"
        }

    except Exception:
        raise HTTPException(status_code=503,detail="Database connection failed")


