from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Boolean, BigInteger
from sqlalchemy.orm import relationship, declarative_base
from datetime import datetime, UTC

Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    
    id = Column(BigInteger, primary_key=True)  # Telegram ID
    username = Column(String, nullable=True)
    full_name = Column(String)
    balance = Column(Float, default=0.0)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC))
    is_admin = Column(Boolean, default=False)
    
    bets = relationship("Bet", back_populates="user")

class Session(Base):
    __tablename__ = 'sessions'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    session_number = Column(Integer, unique=True)
    start_time = Column(DateTime)
    bet_close_time = Column(DateTime)
    draw_time = Column(DateTime)
    status = Column(String, default="OPEN")  # OPEN, CLOSED, DRAWING, FINISHED
    winning_number = Column(Integer, nullable=True)  # For AD mode (00-99)
    winning_number_sd = Column(Integer, nullable=True)  # For SD mode (0-9)
    server_seed = Column(String, nullable=True)
    seed_hash = Column(String, nullable=True)
    
    bets = relationship("Bet", back_populates="session")

class Bet(Base):
    __tablename__ = 'bets'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey('users.id'))
    session_id = Column(Integer, ForeignKey('sessions.id'))
    numbers = Column(String)  # Comma separated numbers or JSON
    bet_mode = Column(String, default="AD")  # AD (All Digits), SD (Single Digit)
    stake = Column(Float)
    potential_win = Column(Float)
    payout = Column(Float, default=0.0)
    status = Column(String, default="PENDING")  # PENDING, WON, LOST
    created_at = Column(DateTime, default=lambda: datetime.now(UTC))
    
    user = relationship("User", back_populates="bets")
    session = relationship("Session", back_populates="bets")

class Transaction(Base):
    __tablename__ = 'transactions'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey('users.id'))
    amount = Column(Float)
    type = Column(String)  # DEPOSIT, WITHDRAWAL, BET, WIN
    status = Column(String, default="PENDING")
    created_at = Column(DateTime, default=lambda: datetime.now(UTC))

class ChatMessage(Base):
    __tablename__ = 'chat_messages'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey('users.id'))
    user_full_name = Column(String)
    user_username = Column(String, nullable=True)
    content = Column(String)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC))
    likes_count = Column(Integer, default=0)
    liked_by = Column(String, default="")  # Comma-separated list of user ids who liked this
