"""Compose only. Establish an unprivileged effective role for commerce transactions."""

import asyncio

from sqlalchemy import text

from app.db.session import engine


async def provision():
    async with engine.begin() as conn:
        if not await conn.scalar(
            text("SELECT 1 FROM pg_roles WHERE rolname='twiggy_commerce'")
        ):
            await conn.execute(text("CREATE ROLE twiggy_commerce NOLOGIN"))
        if await conn.scalar(
            text(
                "SELECT rolsuper OR rolbypassrls OR rolcanlogin FROM pg_roles WHERE rolname='twiggy_commerce'"
            )
        ):
            raise RuntimeError("Expected a restricted local commerce role")
        for statement in [
            "GRANT USAGE ON SCHEMA public TO twiggy_commerce",
            "GRANT SELECT ON profiles, restaurants, dishes TO twiggy_commerce",
            # PostgreSQL row locks require update privilege on at least one column.
            "GRANT UPDATE(revision) ON profiles TO twiggy_commerce",
            "GRANT UPDATE(closed) ON restaurants TO twiggy_commerce",
            "GRANT UPDATE(available) ON dishes TO twiggy_commerce",
            "GRANT SELECT,INSERT,UPDATE ON carts,order_previews,orders TO twiggy_commerce",
            "GRANT SELECT,INSERT,DELETE ON cart_items TO twiggy_commerce",
            "GRANT SELECT,INSERT ON order_items TO twiggy_commerce",
            "GRANT SELECT,INSERT,UPDATE ON chats,chat_turns TO twiggy_commerce",
        ]:
            await conn.execute(text(statement))
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(provision())
