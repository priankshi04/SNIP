from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, Session
from app.core.config import settings
#how every request talk to postgres

# Create PostgreSQL engine
#  a connection pool of 20. A small overflow keeps a request that needs
# a second connection (rate limiter) from starving when the pool is busy.
engine = create_engine(settings.DATABASE_URL,pool_pre_ping=True,pool_size=20,max_overflow=5,pool_timeout=10,)

# Create database session factory
SessionLocal = sessionmaker(bind=engine,autoflush=False,autocommit=False)

# Automatically apply tenant context at the beginning of every transaction

# Apply authenticated context at the beginning of every transaction
@event.listens_for(Session, "after_begin")
def set_database_context(session, transaction, connection):

    tenant_id = session.info.get("tenant_id")
    user_id = session.info.get("user_id")
    user_role = session.info.get("user_role")

    if tenant_id:
        connection.execute(
            text("""SELECT set_config('app.current_tenant_id',:tenant_id,true)"""),
            {"tenant_id": tenant_id}
        )

    if user_id:
        connection.execute(
            text("""SELECT set_config('app.current_user_id',:user_id,true)"""),
            {"user_id": user_id}
        )

    if user_role:
        connection.execute(
            text("""SELECT set_config('app.current_user_role',:user_role,true )"""),
            {"user_role": user_role}
        )


# Database dependency
def get_db():

    db = SessionLocal()   # new session for this request

    try:
        yield db   # your route uses it

    finally:
        db.close()  # returns the connection to the pool
