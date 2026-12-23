#creates the "master blueprint" class (Base) in SQLAlchemy that all your database tables inherit from
from sqlalchemy.orm import DeclarativeBase
class Base(DeclarativeBase):
    pass
#parent of all tables