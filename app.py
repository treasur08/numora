from fastapi import FastAPI, Request, Depends, HTTPException, Form
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func
from database import get_db, init_db, start_ping_task
from models import User, Session as BetSession, Bet, Transaction, ChatMessage
from sqlalchemy.future import select
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta, UTC
import os
import asyncio

# In-memory storage for last message time (anti-spam)
user_last_message = {}
SPAM_COOLDOWN = 10  # 10 seconds cooldown

app = FastAPI()

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

# Simple players online counter (in-memory, resets on restart)
players_online = set()
user_timeout = {}

async def remove_user_after_timeout(user_id: int):
    await asyncio.sleep(60)  # Remove after 1 minute of inactivity
    if user_id in players_online:
        players_online.remove(user_id)
    if user_id in user_timeout:
        del user_timeout[user_id]

def get_multiplier(num_selected, bet_mode="AD"):
    if bet_mode == "SD":
        return 9
    if num_selected <= 1:
        return 100
    elif num_selected <= 3:
        return int(100 / num_selected * 0.9)
    elif num_selected <= 5:
        return int(100 / num_selected * 0.8)
    elif num_selected <=7:
        return int(100 / num_selected * 0.7)
    else:
        return int(100 / num_selected *0.6)

class BetRequest(BaseModel):
    user_id: int
    session_id: int
    numbers: List[int]
    stake: float
    bet_mode: str = "AD"  # "AD" or "SD"

@app.post("/api/bet")
async def place_bet(bet_req: BetRequest, db: AsyncSession = Depends(get_db)):
    # 1. Validate User
    result = await db.execute(select(User).where(User.id == bet_req.user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # 2. Validate Session
    result = await db.execute(select(BetSession).where(BetSession.id == bet_req.session_id))
    session = result.scalar_one_or_none()
    if not session or session.status != "OPEN":
        raise HTTPException(status_code=400, detail="Session is not open for betting")
    
    # 3. Validate Bet
    if bet_req.bet_mode == "SD":
        # SD mode: stake is per digit, total cost = stake * num of digits
        if bet_req.stake < 2 or bet_req.stake > 1000:
            raise HTTPException(status_code=400, detail="Stake per digit must be between $2 and $1000")
        if len(bet_req.numbers) < 1:
            raise HTTPException(status_code=400, detail="Select at least 1 digit for Single Digit mode")
        for num in bet_req.numbers:
            if not (0 <= num <= 9):
                raise HTTPException(status_code=400, detail="Digits must be between 0 and 9 for Single Digit mode")
    else:  # AD mode
        if bet_req.stake < 2:
            raise HTTPException(status_code=400, detail="Minimum bet is $2")
        if not (1 <= len(bet_req.numbers) <= 10):
            raise HTTPException(status_code=400, detail="Select 1 to 10 numbers for All Digits mode")
        for num in bet_req.numbers:
            if not (1 <= num <= 100):
                raise HTTPException(status_code=400, detail="Numbers must be between 1 and 100 for All Digits mode")

    # Calculate total cost
    if bet_req.bet_mode == "SD":
        total_cost = bet_req.stake * len(bet_req.numbers)
    else:
        total_cost = bet_req.stake
        
    if user.balance < total_cost:
        raise HTTPException(status_code=400, detail=f"Insufficient balance. Need ${total_cost:.2f}")
    
    multiplier = get_multiplier(len(bet_req.numbers), bet_req.bet_mode)
    potential_win = bet_req.stake * multiplier if bet_req.bet_mode == "SD" else bet_req.stake * multiplier

    # 4. Process Bet
    user.balance -= total_cost
    
    new_bet = Bet(
        user_id=user.id,
        session_id=session.id,
        numbers=",".join(map(str, bet_req.numbers)),
        bet_mode=bet_req.bet_mode,
        stake=bet_req.stake,
        potential_win=potential_win,
        status="PENDING"
    )
    
    tx = Transaction(
        user_id=user.id,
        amount=-total_cost,
        type="BET",
        status="COMPLETED"
    )
    
    db.add(new_bet)
    db.add(tx)
    await db.commit()
    
    return {"status": "success", "balance": user.balance}

@app.get("/api/history/{user_id}")
async def get_bet_history(user_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Bet, BetSession.session_number, BetSession.winning_number, BetSession.winning_number_sd, BetSession.status)
        .join(BetSession, Bet.session_id == BetSession.id)
        .where(Bet.user_id == user_id)
        .order_by(Bet.created_at.desc())
        .limit(50)
    )
    history = []
    for bet, session_num, winning_number, winning_number_sd, session_status in result:
        # Only show winning number and WON status if session is FINISHED
        show_winning_number = session_status == "FINISHED"
        show_status = bet.status if session_status == "FINISHED" else "PENDING"
        show_payout = bet.payout if session_status == "FINISHED" else 0
        relevant_winning_number = winning_number_sd if bet.bet_mode == "SD" else winning_number
        history.append({
            "session_number": session_num,
            "numbers": bet.numbers,
            "stake": bet.stake,
            "payout": show_payout,
            "status": show_status,
            "winning_number": relevant_winning_number if show_winning_number else None,
            "bet_mode": bet.bet_mode,
            "created_at": bet.created_at.isoformat()
        })
    return history

# Chat message request model
class ChatMessageRequest(BaseModel):
    user_id: int
    content: str

@app.post("/api/chat/send")
async def send_chat_message(req: ChatMessageRequest, db: AsyncSession = Depends(get_db)):
    # Check if user exists
    result = await db.execute(select(User).where(User.id == req.user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Anti-spam check
    now = datetime.now(UTC)
    last_time = user_last_message.get(req.user_id, datetime(1970, 1, 1, tzinfo=UTC))
    if (now - last_time).total_seconds() < SPAM_COOLDOWN:
        remaining = SPAM_COOLDOWN - int((now - last_time).total_seconds())
        raise HTTPException(status_code=429, detail=f"Please wait {remaining} seconds before sending another message")
    
    # Create chat message
    new_message = ChatMessage(
        user_id=user.id,
        user_full_name=user.full_name,
        user_username=user.username,
        content=req.content.strip()
    )
    db.add(new_message)
    
    # Delete old messages if we have more than 60
    result = await db.execute(select(ChatMessage).order_by(ChatMessage.created_at.desc()))
    all_messages = result.scalars().all()
    if len(all_messages) >= 60:
        # Delete the oldest ones
        num_to_delete = len(all_messages) - 59  # Keep 59, add 1 makes 60
        old_messages = all_messages[-num_to_delete:]
        for msg in old_messages:
            await db.delete(msg)
    
    await db.commit()
    await db.refresh(new_message)
    
    # Update last message time
    user_last_message[req.user_id] = now
    
    return {
        "status": "success",
        "message": {
            "id": new_message.id,
            "user_id": new_message.user_id,
            "user_full_name": new_message.user_full_name,
            "user_username": new_message.user_username,
            "content": new_message.content,
            "created_at": new_message.created_at.isoformat(),
            "likes_count": new_message.likes_count,
            "liked_by": new_message.liked_by
        }
    }

@app.get("/api/chat/messages")
async def get_chat_messages(db: AsyncSession = Depends(get_db)):
    # Get last 100 messages
    result = await db.execute(
        select(ChatMessage)
        .order_by(ChatMessage.created_at.desc())
        .limit(100)
    )
    messages = result.scalars().all()
    # Reverse to show oldest first
    messages = list(reversed(messages))
    
    return [
        {
            "id": msg.id,
            "user_id": msg.user_id,
            "user_full_name": msg.user_full_name,
            "user_username": msg.user_username,
            "content": msg.content,
            "created_at": msg.created_at.isoformat(),
            "likes_count": msg.likes_count,
            "liked_by": msg.liked_by
        }
        for msg in messages
    ]

@app.post("/api/chat/{message_id}/like")
async def like_chat_message(message_id: int, user_id: int = Form(...), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(ChatMessage).where(ChatMessage.id == message_id))
    message = result.scalar_one_or_none()
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")
    
    # Check if user already liked
    liked_list = message.liked_by.split(",") if message.liked_by else []
    user_id_str = str(user_id)
    if user_id_str in liked_list:
        # Unlike
        liked_list.remove(user_id_str)
        message.likes_count = max(0, message.likes_count - 1)
    else:
        # Like
        liked_list.append(user_id_str)
        message.likes_count += 1
    
    message.liked_by = ",".join(liked_list)
    await db.commit()
    
    return {
        "status": "success",
        "likes_count": message.likes_count,
        "liked_by": message.liked_by
    }

@app.get("/api/admin/users")
async def get_users(auth: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    if auth != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")
    
    result = await db.execute(select(User))
    users = result.scalars().all()
    return [{"id": u.id, "username": u.username, "full_name": u.full_name, "balance": u.balance} for u in users]

@app.get("/api/admin/user/{user_id}/bets")
async def get_user_bets(user_id: int, auth: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    if auth != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")
    
    result = await db.execute(
        select(Bet, BetSession.session_number)
        .join(BetSession, Bet.session_id == BetSession.id)
        .where(Bet.user_id == user_id)
        .order_by(Bet.created_at.desc())
    )
    bets = []
    for bet, session_num in result:
        bets.append({
            "id": bet.id,
            "session_number": session_num,
            "numbers": bet.numbers,
            "stake": bet.stake,
            "payout": bet.payout,
            "status": bet.status
        })
    return bets

@app.post("/api/admin/user/{user_id}/balance")
async def update_user_balance(user_id: int, auth: str = Form(...), balance: float = Form(...), db: AsyncSession = Depends(get_db)):
    if auth != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")
    
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    user.balance = balance
    await db.commit()
    
    return {"status": "success", "balance": user.balance}

@app.post("/api/admin/user/{user_id}/delete")
async def delete_user(user_id: int, auth: str = Form(...), db: AsyncSession = Depends(get_db)):
    if auth != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")
    
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Delete user bets and transactions
    bets_result = await db.execute(select(Bet).where(Bet.user_id == user.id))
    bets = bets_result.scalars().all()
    for bet in bets:
        await db.delete(bet)
    
    txs_result = await db.execute(select(Transaction).where(Transaction.user_id == user.id))
    txs = txs_result.scalars().all()
    for tx in txs:
        await db.delete(tx)
    
    await db.delete(user)
    await db.commit()
    
    return {"status": "success"}

@app.get("/admin")
async def admin_page(request: Request):
    return templates.TemplateResponse("admin_login.html", {"request": request})

@app.post("/admin/login")
async def admin_login(request: Request, password: str = Form(...)):
    if password == ADMIN_PASSWORD:
        return RedirectResponse(url=f"/admin/dashboard?auth={ADMIN_PASSWORD}", status_code=303)
    return templates.TemplateResponse("admin_login.html", {"request": request, "error": "Unauthorized"})

@app.get("/admin/dashboard")
async def admin_dashboard(request: Request, auth: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    if auth != ADMIN_PASSWORD:
        return RedirectResponse(url="/admin")
    
    # Fetch stats
    total_users = await db.execute(select(func.count(User.id)))
    total_users = total_users.scalar()
    
    total_bets_vol = await db.execute(select(func.sum(Bet.stake)))
    total_bets_vol = total_bets_vol.scalar() or 0
    
    pending_withdrawals = await db.execute(select(func.count(Transaction.id)).where(Transaction.type == "WITHDRAWAL", Transaction.status == "PENDING"))
    pending_withdrawals = pending_withdrawals.scalar()
    
    # Get users list
    result = await db.execute(select(User))
    users = result.scalars().all()
    
    # Exposure risk
    result = await db.execute(select(BetSession).where(BetSession.status.in_(["OPEN", "CLOSED"])).order_by(BetSession.draw_time.desc()).limit(1))
    current_session = result.scalar_one_or_none()
    
    risk_data = {}
    if current_session:
        bets_result = await db.execute(select(Bet).where(Bet.session_id == current_session.id))
        bets = bets_result.scalars().all()
        for bet in bets:
            nums = [int(n.strip()) for n in bet.numbers.split(",")]
            multiplier = get_multiplier(len(nums), bet.bet_mode)
            for n in nums:
                risk_data[n] = risk_data.get(n, 0) + (bet.stake * multiplier)

    return templates.TemplateResponse("admin_dashboard.html", {
        "request": request,
        "stats": {
            "total_users": total_users,
            "total_bets_vol": total_bets_vol,
            "pending_withdrawals": pending_withdrawals
        },
        "risk_data": risk_data,
        "current_session": current_session,
        "users": users,
        "auth": auth
    })

@app.post("/api/admin/draw")
async def manual_draw(session_id: int = Form(...), winning_number: Optional[int] = Form(None), winning_number_sd: Optional[int] = Form(None), auth: str = Form(...), db: AsyncSession = Depends(get_db)):
    if auth != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")
    
    if winning_number is not None and not (1 <= winning_number <= 100):
        raise HTTPException(status_code=400, detail="All Digits number must be between 1 and 100")
    if winning_number_sd is not None and not (0 <= winning_number_sd <= 9):
        raise HTTPException(status_code=400, detail="Single Digit number must be between 0 and 9")
        
    result = await db.execute(select(BetSession).where(BetSession.id == session_id))
    session = result.scalar_one_or_none()
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    if session.status == "FINISHED":
        raise HTTPException(status_code=400, detail="Session already finished")

    if winning_number is not None:
        session.winning_number = winning_number
    if winning_number_sd is not None:
        session.winning_number_sd = winning_number_sd
    
    await db.commit()
    return {"status": "success", "message": "Winning number(s) set! They will be revealed at the normal draw time"}

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

@app.on_event("startup")
async def startup_event():
    await init_db()
    start_ping_task()

@app.post("/api/players-online/{user_id}")
async def update_players_online(user_id: int):
    players_online.add(user_id)
    
    # Cancel previous timeout if exists
    if user_id in user_timeout:
        user_timeout[user_id].cancel()
    
    # Create new timeout
    task = asyncio.create_task(remove_user_after_timeout(user_id))
    user_timeout[user_id] = task
    
    return {"count": len(players_online)}

@app.get("/api/players-online")
async def get_players_online():
    return {"count": len(players_online)}

@app.get("/")
async def read_root(request: Request, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(BetSession)
        .where(BetSession.status.in_(["OPEN", "CLOSED"]))
        .order_by(BetSession.draw_time.desc())
        .limit(1)
    )
    current_session = result.scalar_one_or_none()
    
    # Get last 7 finished sessions
    last_7_result = await db.execute(
        select(BetSession)
        .where(BetSession.status == "FINISHED")
        .order_by(BetSession.draw_time.desc())
        .limit(7)
    )
    last_7_sessions = last_7_result.scalars().all()
    
    return templates.TemplateResponse("index.html", {
        "request": request,
        "current_session": current_session,
        "initial_players": len(players_online),
        "last_7_sessions": last_7_sessions
    })

@app.get("/api/user/{user_id}")
async def get_user_info(user_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user:
        return {"id": user.id, "balance": user.balance, "full_name": user.full_name}
    return {"error": "User not found"}
