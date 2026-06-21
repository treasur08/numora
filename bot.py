import os
import asyncio
import logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from dotenv import load_dotenv
from sqlalchemy.future import select
from database import AsyncSessionLocal, init_db
from models import User, Session as BetSession, Bet
from datetime import datetime
from zoneinfo import ZoneInfo

load_dotenv()

API_TOKEN = os.getenv("BOT_TOKEN")
MINI_APP_URL = os.getenv("MINI_APP_URL")
ADMIN_ID = os.getenv("ADMIN_ID")
TIMEZONE = os.getenv("TIMEZONE", "UTC")
CHANNEL_LINK = os.getenv("CHANNEL_LINK", "")  # Add this to .env

# Configure logging
logging.basicConfig(level=logging.INFO)

bot = Bot(token=API_TOKEN)
dp = Dispatcher()

def truncate_name(name, max_length=20):
    if len(name) > max_length:
        return name[:max_length-2] + "..."
    return name

async def get_user(session, user_id, full_name, username):
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        user = User(id=user_id, full_name=full_name, username=username, balance=0.0)
        session.add(user)
        await session.commit()
    return user

async def get_current_session(db_session):
    # Get the latest active session
    result = await db_session.execute(
        select(BetSession)
        .where(BetSession.status.in_(["OPEN", "CLOSED"]))
        .order_by(BetSession.draw_time.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()

@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    async with AsyncSessionLocal() as db_session:
        user = await get_user(db_session, message.from_user.id, message.from_user.full_name, message.from_user.username)
        current_session = await get_current_session(db_session)
        
        display_name = truncate_name(user.full_name)
        
        # Build welcome text with HTML
        welcome_text = f"Welcome to <b>NUMORA</b>, "
        
        # Add user link
        if message.from_user.username:
            welcome_text += f'<a href="t.me/{message.from_user.username}">{display_name}</a>!'
        else:
            welcome_text += f'{display_name}!'
            
        welcome_text += '\n\n'
        
        # Add balance
        welcome_text += f'<b>Balance:</b> ${user.balance:.2f}\n'
        
        if current_session:
            welcome_text += f'<b>Session:</b> #{current_session.session_number}\n'
            
            # Format time with timezone
            tz = ZoneInfo(TIMEZONE)
            draw_time_local = current_session.draw_time.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
            draw_time_str = draw_time_local.strftime('%b %d, %H:%M')
            welcome_text += f'<b>Next Draw:</b> {draw_time_str}\n\n'
            # Status with color emoji
            if current_session.status == "OPEN":
                status_text = "🟢 OPEN"
            elif current_session.status == "CLOSED":
                status_text = "🔴 CLOSED"
            elif current_session.status == "FINISHED":
                status_text = "✅ FINISHED"
            else:
                status_text = current_session.status
            welcome_text += f'<b>Status:</b> {status_text}\n'
        else:
            welcome_text += '<b>Session:</b> No active session\n'
            welcome_text += f'<b>Next Draw:</b> TBD\n'
        welcome_text += f'<b>Timezone:</b> {TIMEZONE}\n'
        
        # Build keyboard
        kb = [
            [InlineKeyboardButton(text="🚀 Place Bet", web_app=WebAppInfo(url=MINI_APP_URL))],
            [
                InlineKeyboardButton(text="👤 My Profile", callback_data="profile"),
                InlineKeyboardButton(text="📊 Rules", callback_data="game_info")
            ],
            [InlineKeyboardButton(text="📜 Bet History", callback_data="bet_history")]
        ]
        
        if CHANNEL_LINK:
            kb.insert(1, [InlineKeyboardButton(text="📢 Channel", url=CHANNEL_LINK)])
        
        if str(message.from_user.id) == str(ADMIN_ID):
            kb.append([InlineKeyboardButton(text="🛠 Admin Dashboard", web_app=WebAppInfo(url=f"{MINI_APP_URL}/admin"))])
            
        reply_markup = InlineKeyboardMarkup(inline_keyboard=kb)
        
        # Disable link previews and send message
        await message.answer(
            welcome_text,
            reply_markup=reply_markup,
            parse_mode="HTML",
            disable_web_page_preview=True
        )

@dp.callback_query(F.data == "profile")
async def process_profile(callback_query: types.CallbackQuery):
    async with AsyncSessionLocal() as db_session:
        result = await db_session.execute(select(User).where(User.id == callback_query.from_user.id))
        user = result.scalar_one_or_none()
        
        profile_text = "👤 <b>USER PROFILE</b>\n\n"
        
        display_name = truncate_name(user.full_name)
        if user.username:
            profile_text += f'• <b>Name:</b> <a href="t.me/{user.username}">{display_name}</a>\n'
        else:
            profile_text += f'• <b>Name:</b> {display_name}\n'
            
        profile_text += f'• <b>ID:</b> <code>{user.id}</code>\n'
        profile_text += f'• <b>Balance:</b> <b style="color: #10B981">${user.balance:.2f}</b>\n'
        profile_text += f'• <b>Joined:</b> {user.created_at.strftime("%Y-%m-%d")}\n'
        
        await callback_query.message.edit_text(
            profile_text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Back", callback_data="back_to_main")]
            ]),
            parse_mode="HTML",
            disable_web_page_preview=True
        )

@dp.callback_query(F.data == "bet_history")
async def process_bet_history(callback_query: types.CallbackQuery):
    async with AsyncSessionLocal() as db_session:
        # Get user's last 5 bets
        result = await db_session.execute(
            select(Bet, BetSession.session_number)
            .join(BetSession, Bet.session_id == BetSession.id)
            .where(Bet.user_id == callback_query.from_user.id)
            .order_by(Bet.created_at.desc())
            .limit(5)
        )
        bets = result.all()
        
        if not bets:
            history_text = "📜 <b>BET HISTORY</b>\n\nYou haven't placed any bets yet!"
        else:
            history_text = "📜 <b>BET HISTORY</b>\n\n"
            for bet, session_num in bets:
                history_text += f"<b>Session #{session_num}</b>\n"
                history_text += f"Numbers: {bet.numbers}\n"
                history_text += f"Stake: ${bet.stake:.2f}\n"
                status_emoji = "✅" if bet.status == "WON" else "❌"
                history_text += f"Status: {status_emoji} {bet.status}\n"
                if bet.payout > 0:
                    history_text += f"<b style='color: #10B981'>Payout: +${bet.payout:.2f}</b>\n"
                history_text += "────────────────────\n"
        
        await callback_query.message.edit_text(
            history_text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Back", callback_data="back_to_main")]
            ]),
            parse_mode="HTML"
        )

@dp.callback_query(F.data == "game_info")
async def process_game_info(callback_query: types.CallbackQuery):
    info_text = "ℹ️ <b>RULES (MINI APP)</b>\n\n"

    info_text += "1) <b>Open the mini app</b>: tap <b>🚀 Place Bet</b> in Telegram.\n"
    info_text += "2) <b>Login</b>: you are logged in automatically using your Telegram user data (no separate password).\n\n"

    info_text += "3) <b>Bet</b>: pick one or more numbers in <b>1–100</b> (up to <b>10</b> numbers) and enter your stake (min <b>$2</b>).\n"
    info_text += "4) <b>Win condition</b>: if the drawn number is included in your selected numbers, you win.\n"
    info_text += "   Payout = your stake × <b>multiplier</b> (multiplier is shown in the mini app).\n\n"

    info_text += "5) <b>Provably fair</b> (server seed generation):\n"
    info_text += "   • For each session, the server creates a <b>server seed</b> and publishes the <b>seed hash</b> before betting closes.\n"
    info_text += "   • After betting, the winning number is computed from the committed <b>server seed</b> (HMAC hashing) and the session id.\n"
    info_text += "   • After the session, you can verify fairness by hashing the revealed server seed and confirming it matches the published <b>seed hash</b>.\n\n"

    info_text += "6) <b>Fairness guarantee</b>: outcomes are determined only by the already-committed server seed + session data, so results cannot be changed after betting closes." 

    await callback_query.message.edit_text(
        info_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Back", callback_data="back_to_main")]
        ]),
        parse_mode="HTML"
    )

@dp.callback_query(F.data == "back_to_main")
async def back_to_main(callback_query: types.CallbackQuery):
    # First, delete the current message
    await callback_query.message.delete()
    # Then, create a new "fake" message object to send to cmd_start
    class FakeMessage:
        def __init__(self, from_user, chat):
            self.from_user = from_user
            self.chat = chat
            self.text = "/start"
        async def answer(self, *args, **kwargs):
            # We'll need to simulate message.answer using bot.send_message
            await bot.send_message(self.chat.id, *args, **kwargs)
    # Now call cmd_start with our fake message
    await cmd_start(FakeMessage(callback_query.from_user, callback_query.message.chat))
    await callback_query.answer()

async def main():
    await init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

