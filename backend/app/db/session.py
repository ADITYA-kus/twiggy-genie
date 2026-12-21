from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings

engine = create_async_engine(settings.db_url, pool_pre_ping=True)
Session = async_sessionmaker(engine, expire_on_commit=False)


async def database():
    async with Session() as session:
        yield session
