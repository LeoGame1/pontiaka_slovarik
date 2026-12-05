from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Base

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "pontic.db"

engine = create_async_engine(f"sqlite+aiosqlite:///{DB_PATH.as_posix()}")
session_factory = async_sessionmaker(engine, expire_on_commit=False)

async def init_db():
               DB_PATH.parent.mkdir(exist_ok=True)
               async with engine.begin() as conn:
                       await conn.run_sync(Base.metadata.create_all)