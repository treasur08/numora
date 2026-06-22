import asyncio
import logging
from datetime import datetime, timedelta, UTC
from sqlalchemy.future import select
from sqlalchemy import update
from database import AsyncSessionLocal, init_db
from models import Session, Bet, User, Transaction
from utils import generate_server_seed, get_seed_hash, get_winning_number

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_multiplier(num_selected, bet_mode="AD"):
    if bet_mode == "SD":
        return 9
    if num_selected <= 1:
        return 100
    elif num_selected <=3:
        return int(100 / num_selected * 0.9)
    elif num_selected <=5:
        return int(100 / num_selected * 0.8)
    elif num_selected <=7:
        return int(100 / num_selected * 0.7)
    else:
        return int(100 / num_selected * 0.6)

async def create_next_session():
    async with AsyncSessionLocal() as db_session:
        # Get last session number
        result = await db_session.execute(select(Session).order_by(Session.session_number.desc()).limit(1))
        last_session = result.scalar_one_or_none()
        
        next_number = (last_session.session_number + 1) if last_session else 1
        
        # Default schedule: Starts now, closes in 1h 45m, draws in 2h
        now = datetime.now(UTC)
        start_time = now
        bet_close_time = now + timedelta(minutes=105)
        draw_time = now + timedelta(hours=2)
        
        server_seed = generate_server_seed()
        seed_hash = get_seed_hash(server_seed)
        
        new_session = Session(
            session_number=next_number,
            start_time=start_time,
            bet_close_time=bet_close_time,
            draw_time=draw_time,
            status="OPEN",
            server_seed=server_seed,
            seed_hash=seed_hash
        )
        
        db_session.add(new_session)
        await db_session.commit()
        logger.info(f"Created new session #{next_number}")
        return new_session

async def process_sessions():
    await init_db()  # Initialize database tables before starting
    while True:
        try:
            async with AsyncSessionLocal() as db_session:
                now = datetime.now(UTC)
                
                # 1. Close betting for sessions past bet_close_time
                await db_session.execute(
                    update(Session)
                    .where(Session.status == "OPEN")
                    .where(Session.bet_close_time <= now)
                    .values(status="CLOSED")
                )
                
                # 2. Draw winning number for closed sessions past draw_time
                result = await db_session.execute(
                    select(Session)
                    .where(Session.status == "CLOSED")
                    .where(Session.draw_time <= now)
                )
                sessions_to_draw = result.scalars().all()
                
                for session in sessions_to_draw:
                    # Check if admin already set a winning number for AD mode
                    winning_number_ad = session.winning_number
                    if not winning_number_ad:
                        winning_number_ad = get_winning_number(session.server_seed, session.id)
                        session.winning_number = winning_number_ad
                    
                    # Check if admin already set a winning number for SD mode
                    winning_number_sd = session.winning_number_sd
                    if not winning_number_sd:
                        # Generate a random SD number (0-9)
                        import random
                        winning_number_sd = random.randint(0, 9)
                        session.winning_number_sd = winning_number_sd
                    
                    session.status = "FINISHED"
                    
                    # Process bets
                    bets_result = await db_session.execute(
                        select(Bet).where(Bet.session_id == session.id)
                    )
                    bets = bets_result.scalars().all()
                    
                    for bet in bets:
                        selected_numbers = [int(n.strip()) for n in bet.numbers.split(",")]
                        # Determine the relevant winning number based on bet mode
                        relevant_winning_number = winning_number_sd if bet.bet_mode == "SD" else winning_number_ad
                        if relevant_winning_number in selected_numbers:
                            bet.status = "WON"
                            multiplier = get_multiplier(len(selected_numbers), bet.bet_mode)
                            bet.payout = bet.stake * multiplier
                            
                            # Update user balance
                            user_result = await db_session.execute(
                                select(User).where(User.id == bet.user_id)
                            )
                            user = user_result.scalar_one()
                            user.balance += bet.payout
                            
                            # Record transaction
                            tx = Transaction(
                                user_id=user.id,
                                amount=bet.payout,
                                type="WIN",
                                status="COMPLETED"
                            )
                            db_session.add(tx)
                        else:
                            bet.status = "LOST"
                    
                    logger.info(f"Session #{session.session_number} finished. AD number: {winning_number_ad}, SD number: {winning_number_sd}")
                
                await db_session.commit()
                
                # 3. Create new session if no OPEN session exists
                result = await db_session.execute(
                    select(Session).where(Session.status == "OPEN")
                )
                if not result.scalar_one_or_none():
                    await create_next_session()
                    
        except Exception as e:
            logger.error(f"Error in scheduler: {e}")
            
        await asyncio.sleep(60) # Check every minute

if __name__ == "__main__":
    asyncio.run(process_sessions())
