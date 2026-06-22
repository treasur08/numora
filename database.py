import os
import asyncio
import aiohttp
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, QueuePool
from dotenv import load_dotenv
from models import Base

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./numora.db")

# Handle PostgreSQL connection pooling and async setup
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
elif DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+asyncpg://")

# Configure engine based on database type
if "postgresql" in DATABASE_URL:
    engine = create_async_engine(
        DATABASE_URL,
        echo=False,
        pool_pre_ping=True,
        poolclass=QueuePool,
        pool_size=5,
        max_overflow=10,
    )
else:
    engine = create_async_engine(DATABASE_URL, echo=False)

AsyncSessionLocal = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)

async def init_db():
    async with engine.begin() as conn:
        # Check and add winning_number_sd column if missing
        from sqlalchemy import text
        if "sqlite" in DATABASE_URL:
            result = await conn.execute(text("PRAGMA table_info(sessions)"))
            columns = [row[1] for row in result]
            if "winning_number_sd" not in columns:
                await conn.execute(text("ALTER TABLE sessions ADD COLUMN winning_number_sd INTEGER"))
            
            # Check and add bet_mode to bets table
            result = await conn.execute(text("PRAGMA table_info(bets)"))
            columns = [row[1] for row in result]
            if "bet_mode" not in columns:
                await conn.execute(text("ALTER TABLE bets ADD COLUMN bet_mode VARCHAR(10) DEFAULT 'AD'"))
        
        # await conn.run_sync(Base.metadata.drop_all) # Uncomment for testing
        await conn.run_sync(Base.metadata.create_all)

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session

async def ping_server():
    """Ping server to keep it alive. Runs every 6 minutes if PING=true in env"""
    if not os.getenv("PING", "false").lower() == "true":
        return
    
    server_url = os.getenv("SERVER_URL", "http://localhost:8000")
    
    while True:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{server_url}/api/players-online", timeout=aiohttp.ClientTimeout(total=10)) as response:
                    if response.status == 200:
                        print(f"Server ping successful: {response.status}")
        except Exception as e:
            print(f"Server ping failed: {e}")
        
        await asyncio.sleep(360)  # 6 minutes

def start_ping_task():
    """Start the ping task if enabled"""
    if os.getenv("PING", "false").lower() == "true":
        try:
            asyncio.create_task(ping_server())
        except RuntimeError:
            # Event loop not running yet, will be called later
            pass
