# Fix for Python 3.13 (Render removing imghdr)
import sys, types
if sys.version_info >= (3, 13):
    sys.modules["imghdr"] = types.ModuleType("imghdr")

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, CallbackQueryHandler
import re, random, string, os, json
from datetime import datetime
from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.tl.functions.users import GetFullUserRequest
import asyncio
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
import uuid
import time
import logging

# ==========================
# CONFIGURATION
#  ==========================

BOT_TOKEN = os.getenv("BOT_TOKEN")
API_ID = os.getenv("API_ID")
API_HASH = os.getenv("API_HASH")
TELEGRAM_PHONE = os.getenv("TELEGRAM_PHONE")
DATABASE_URL = os.getenv("DATABASE_URL")

# Telethon client for bio checking
telethon_client = None

# Database connection pool
db_pool = None

# Bio check cache: {user_id: {"has_pagal": bool, "fetched_at": timestamp}}
bio_cache = {}
bio_cache_lock = None
BIO_CACHE_TTL = int(os.getenv("BIO_CACHE_TTL", "21600"))  # 6 hours default

async def initialize_telethon():
    """Initialize and login to Telethon for bio checking."""
    global telethon_client, bio_cache_lock
    
    # Initialize cache lock
    bio_cache_lock = asyncio.Lock()
    
    if not API_ID or not API_HASH:
        print("⚠️ Telethon credentials not configured - bio checking disabled")
        return False
    
    # Check if session file exists
    if not os.path.exists("bio_session.session"):
        print("⚠️ Session file not found - bio checking disabled")
        print("ℹ️  To enable bio detection, run LOCAL_AUTH_TELETHON.py on your computer and upload bio_session.session")
        return False
    
    try:
        print("🔄 Initializing Telethon client...")
        telethon_client = TelegramClient(
            "bio_session",
            int(API_ID),
            API_HASH
        )
        
        # Connect and check if authorized
        await telethon_client.connect()
        
        if not await telethon_client.is_user_authorized():
            print("❌ Session is not authorized")
            return False
        
        me = await telethon_client.get_me()
        print(f"✅ Telethon logged in as: {me.first_name} (@{me.username if me.username else 'no_username'})")
        return True
    except Exception as e:
        error_str = str(e)
        
        # Handle corrupted session (used from different IP)
        if "used under two different IP addresses" in error_str or "InvokeWithLayerRequest" in error_str:
            print("❌ Session is corrupted (used from multiple IPs)")
            # Clean up corrupted session
            try:
                if os.path.exists("bio_session.session"):
                    os.remove("bio_session.session")
                print("🗑️  Deleted corrupted session file")
            except:
                pass
            print("ℹ️  To regenerate the session in Replit:")
            print("   1. Run: python setup_telethon.py")
            print("   2. Follow the prompts (use the phone number from secrets)")
            print("   3. Restart the bot")
        else:
            print(f"❌ Failed to initialize Telethon: {e}")
        
        print("⚠️  Bio checking disabled - bot will continue without user ID resolution via Telethon")
        telethon_client = None
        return False

# Admins (numeric Telegram user IDs)
ADMINS = [5229586098, 7962772947, 7880967664, 910096684, 5825027777, 6864194951, 6999316166, 2001575810, 7422906767]  # @A812sss, @iJorvi, @ig_sadhowop

# Active deals in memory
active_deals = {}

# Completed deals history
deal_history = []

# History file path
HISTORY_FILE = "deal_history.json"

# ==========================
# TRIGGER BOT CONFIGURATION
# ==========================

# Logging for trigger bot
logging.basicConfig(format='%(message)s', level=logging.WARNING)
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
logging.getLogger('telethon').setLevel(logging.WARNING)
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('telegram').setLevel(logging.WARNING)

# Trigger bot configuration
TRIGGER_USER_ID = int(os.getenv('TRIGGER_USER_ID', '0'))  # User who can trigger bot
TARGET_GROUP_ID = int(os.getenv('TARGET_GROUP_ID', '0'))  # Target group for sequences

# Client credentials for userbots
CLIENT_1_SESSION = os.getenv('CLIENT_1_SESSION', '')
CLIENT_2_SESSION = os.getenv('CLIENT_2_SESSION', '')
CLIENT_3_SESSION = os.getenv('CLIENT_3_SESSION', '')
CLIENT_4_SESSION = os.getenv('CLIENT_4_SESSION', '')
CLIENT_5_SESSION = os.getenv('CLIENT_5_SESSION', '')
CLIENT_6_SESSION = os.getenv('CLIENT_6_SESSION', '')
CLIENT_7_SESSION = os.getenv('CLIENT_7_SESSION', '')
CLIENT_8_SESSION = os.getenv('CLIENT_8_SESSION', '')

# Invite link hash for target group
INVITE_LINK_HASH = os.getenv('INVITE_LINK_HASH', '')

# Rate limiting configuration
TRIGGER_LIMIT = 2
TRIGGER_WINDOW = 7 * 24 * 60 * 60

# Special users with unlimited access
SPECIAL_USERS = {
    TRIGGER_USER_ID: ["server_1", "server_2", "server_3"],
}

# Server configurations with sequences
SERVERS = {
    "server_1": {
        "name": "server 1",
        "clients": ["client_1", "client_2"],
        "shared_client": "client_3",
        "deal_amount": "$500",
        "buyer": "@buyer_username",
        "seller": "@seller_username",
        "steps": {
            1: "/dd",
            2: "DEAL INFO : USD INR EXCHANGE\nBUYER : @buyer\nSELLER : @seller\nDEAL AMOUNT : $500",
            3: "Agree Both?",
        }
    },
    "server_2": {
        "name": "server 2",
        "clients": ["client_4", "client_5"],
        "shared_client": "client_8",
        "deal_amount": "$200",
        "buyer": "@buyer_username",
        "seller": "@seller_username",
        "steps": {
            1: "/dd",
            2: "DEAL INFO : USD INR EXCHANGE\nBUYER : @buyer\nSELLER : @seller\nDEAL AMOUNT : $200",
            3: "Agree Both?",
        }
    },
    "server_3": {
        "name": "server 3",
        "clients": ["client_6", "client_7"],
        "shared_client": "client_3",
        "deal_amount": "$322",
        "buyer": "@buyer_username",
        "seller": "@seller_username",
        "steps": {
            1: "/dd",
            2: "DEAL INFO : USD INR EXCHANGE\nBUYER : @buyer\nSELLER : @seller\nDEAL AMOUNT : $322",
            3: "Agree Both?",
        }
    }
}

# Global trigger bot state
userbot_clients = {}
active_trigger_deals = {}
pending_server_selection = {}

# ==========================
# HELPER FUNCTIONS
# ==========================

def escape_markdown(text):
    """
    Escape Markdown special characters to prevent formatting issues.
    Escapes: _ * [ ] ( ) ~ ` > # + - = | { } . !
    """
    if not text:
        return text
    escape_chars = ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
    for char in escape_chars:
        text = text.replace(char, '\\' + char)
    return text

def load_history():
    """Load deal history from file."""
    global deal_history
    try:
        if os.path.exists(HISTORY_FILE):
            with open(HISTORY_FILE, 'r') as f:
                deal_history = json.load(f)
            print(f"✅ Loaded {len(deal_history)} deals from history")
    except Exception as e:
        print(f"⚠️ Error loading history: {e}")
        deal_history = []

def save_history():
    """Save deal history to file."""
    try:
        with open(HISTORY_FILE, 'w') as f:
            json.dump(deal_history, f, indent=2)
    except Exception as e:
        print(f"⚠️ Error saving history: {e}")

def generate_trade_id():
    """Generate a random Trade ID."""
    chars = string.ascii_uppercase + string.digits
    return "#TID" + "".join(random.choices(chars, k=6))

def initialize_db_pool():
    """Initialize database connection pool for better performance."""
    global db_pool
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL environment variable not set")
    
    try:
        db_pool = pool.SimpleConnectionPool(
            minconn=2,
            maxconn=10,
            dsn=DATABASE_URL
        )
        print("✅ Database connection pool initialized (2-10 connections)")
        _run_migrations()
    except Exception as e:
        print(f"❌ Failed to initialize database pool: {e}")
        db_pool = None

def _run_migrations():
    """Add any missing columns to existing tables."""
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("ALTER TABLE active_deals ADD COLUMN IF NOT EXISTS amount_remaining NUMERIC")
        cur.execute("ALTER TABLE active_deals ADD COLUMN IF NOT EXISTS total_released NUMERIC DEFAULT 0")
        conn.commit()
        cur.close()
        print("✅ Database migrations checked")
    except Exception as e:
        print(f"⚠️ Migration check (non-fatal): {e}")
        try:
            if conn:
                conn.rollback()
        except Exception:
            pass
    finally:
        if conn:
            return_db_connection(conn)

def _is_conn_alive(conn):
    """Check if a database connection is still usable."""
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.close()
        return True
    except Exception:
        return False

def get_db_connection():
    """Get a database connection from the pool, with health validation."""
    global db_pool
    
    if db_pool is None:
        initialize_db_pool()
    
    if db_pool:
        try:
            conn = db_pool.getconn()
            if _is_conn_alive(conn):
                return conn
            # Connection is dead; discard it and create a fresh one
            try:
                db_pool.putconn(conn, close=True)
            except Exception:
                try:
                    conn.close()
                except Exception:
                    pass
            return psycopg2.connect(DATABASE_URL)
        except Exception as e:
            print(f"⚠️ Error getting connection from pool: {e}")
            return psycopg2.connect(DATABASE_URL)
    else:
        return psycopg2.connect(DATABASE_URL)

def return_db_connection(conn):
    """Return a connection back to the pool, or close if it's a fallback connection."""
    global db_pool
    if not conn:
        return
    
    if db_pool:
        try:
            db_pool.putconn(conn)
        except Exception as e:
            # Connection not from pool (or pool error), close it directly
            print(f"⚠️ Error returning connection to pool, closing directly: {e}")
            try:
                conn.close()
            except:
                pass
    else:
        # No pool available, this is a fallback connection - must close it
        try:
            conn.close()
        except Exception as e:
            print(f"⚠️ Error closing fallback connection: {e}")

def load_active_deals_from_db():
    """Load all active deals from database into memory."""
    global active_deals
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT * FROM active_deals")
        rows = cur.fetchall()
        
        active_deals = {}
        for row in rows:
            trade_id = row['trade_id']
            active_deals[trade_id] = {
                'buyer': row['buyer'],
                'buyer_id': row['buyer_id'],
                'seller': row['seller'],
                'seller_id': row['seller_id'],
                'deal_amount': float(row['deal_amount']) if row['deal_amount'] else 0,
                'received_amount': float(row['received_amount']) if row['received_amount'] else 0,
                'fee_percent': float(row['fee_percent']) if row['fee_percent'] else None,
                'fee_amount': float(row['fee_amount']) if row['fee_amount'] else None,
                'release_amount': float(row['release_amount']) if row['release_amount'] else None,
                'escrow_admin': row['escrow_admin'],
                'escrow_admin_name': row['escrow_admin_name'],
                'escrow_admin_id': row['escrow_admin_id'],
                'source_message_id': row['source_message_id'],
                'created_at': row['created_at'].isoformat() if row['created_at'] else None,
                'amount_remaining': float(row['amount_remaining']) if row.get('amount_remaining') else None,
                'total_released': float(row['total_released']) if row.get('total_released') else 0
            }
        
        cur.close()
        print(f"✅ Loaded {len(active_deals)} active deals from database")
    except Exception as e:
        print(f"⚠️ Error loading active deals from database: {e}")
        active_deals = {}
    finally:
        if conn:
            return_db_connection(conn)

def save_active_deal_to_db(trade_id, deal_data):
    """Save a single active deal to database."""
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute("""
            INSERT INTO active_deals (
                trade_id, buyer, buyer_id, seller, seller_id,
                deal_amount, received_amount, fee_percent, fee_amount, release_amount,
                escrow_admin, escrow_admin_name, escrow_admin_id,
                source_message_id, created_at, amount_remaining, total_released
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (trade_id) DO UPDATE SET
                buyer = EXCLUDED.buyer,
                buyer_id = EXCLUDED.buyer_id,
                seller = EXCLUDED.seller,
                seller_id = EXCLUDED.seller_id,
                deal_amount = EXCLUDED.deal_amount,
                received_amount = EXCLUDED.received_amount,
                fee_percent = EXCLUDED.fee_percent,
                fee_amount = EXCLUDED.fee_amount,
                release_amount = EXCLUDED.release_amount,
                source_message_id = EXCLUDED.source_message_id,
                amount_remaining = EXCLUDED.amount_remaining,
                total_released = EXCLUDED.total_released,
                updated_at = CURRENT_TIMESTAMP
        """, (
            trade_id,
            deal_data['buyer'],
            deal_data.get('buyer_id'),
            deal_data['seller'],
            deal_data.get('seller_id'),
            deal_data['deal_amount'],
            deal_data['received_amount'],
            deal_data.get('fee_percent'),
            deal_data.get('fee_amount'),
            deal_data.get('release_amount'),
            deal_data['escrow_admin'],
            deal_data['escrow_admin_name'],
            deal_data['escrow_admin_id'],
            deal_data.get('source_message_id'),
            deal_data['created_at'],
            deal_data.get('amount_remaining'),
            deal_data.get('total_released', 0)
        ))
        
        conn.commit()
        cur.close()
        print(f"💾 Saved deal {trade_id} to database")
    except Exception as e:
        print(f"⚠️ Error saving deal to database: {e}")
    finally:
        if conn:
            return_db_connection(conn)

def delete_active_deal_from_db(trade_id):
    """Delete an active deal from database."""
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM active_deals WHERE trade_id = %s", (trade_id,))
        conn.commit()
        cur.close()
        print(f"🗑️ Deleted deal {trade_id} from database")
    except Exception as e:
        print(f"⚠️ Error deleting deal from database: {e}")
    finally:
        if conn:
            return_db_connection(conn)

def save_deal_to_history_db(deal_data):
    """Save a completed/refunded deal to history table."""
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Convert escrow_admin_id to integer (it's bigint in database)
        escrow_admin_id = deal_data.get('escrow_admin_id')
        if escrow_admin_id and isinstance(escrow_admin_id, str):
            try:
                escrow_admin_id = int(escrow_admin_id)
            except (ValueError, TypeError):
                escrow_admin_id = None
        
        cur.execute("""
            INSERT INTO deal_history (
                trade_id, buyer, buyer_id, seller, seller_id,
                deal_amount, received_amount, fee_amount, release_amount,
                escrow_admin, escrow_admin_id, escrow_admin_name,
                status, created_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            deal_data['trade_id'],
            deal_data['buyer'],
            deal_data.get('buyer_id'),
            deal_data['seller'],
            deal_data.get('seller_id'),
            deal_data['deal_amount'],
            deal_data.get('received_amount'),
            deal_data.get('fee_amount'),
            deal_data.get('release_amount'),
            deal_data['escrow_admin'],
            escrow_admin_id,
            deal_data.get('escrow_admin_name'),
            deal_data['status'],
            deal_data.get('created_at')
        ))
        
        conn.commit()
        cur.close()
        print(f"📚 Saved deal {deal_data['trade_id']} to history")
    except Exception as e:
        print(f"⚠️ Error saving deal to history: {e}")
    finally:
        if conn:
            return_db_connection(conn)

def _execute_move_deal_to_history(conn, trade_id, deal_data):
    """Execute the SQL transaction to move a deal from active to history."""
    cur = conn.cursor()

    escrow_admin_id = deal_data.get('escrow_admin_id')
    if escrow_admin_id and isinstance(escrow_admin_id, str):
        try:
            escrow_admin_id = int(escrow_admin_id)
        except (ValueError, TypeError):
            escrow_admin_id = None

    cur.execute("""
        INSERT INTO deal_history (
            trade_id, buyer, buyer_id, seller, seller_id,
            deal_amount, received_amount, fee_amount, release_amount,
            escrow_admin, escrow_admin_id, escrow_admin_name,
            status, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (trade_id) DO UPDATE SET
            status = EXCLUDED.status,
            release_amount = EXCLUDED.release_amount,
            fee_amount = EXCLUDED.fee_amount
    """, (
        deal_data['trade_id'],
        deal_data['buyer'],
        deal_data.get('buyer_id'),
        deal_data['seller'],
        deal_data.get('seller_id'),
        deal_data['deal_amount'],
        deal_data.get('received_amount'),
        deal_data.get('fee_amount'),
        deal_data.get('release_amount'),
        deal_data['escrow_admin'],
        escrow_admin_id,
        deal_data.get('escrow_admin_name'),
        deal_data['status'],
        deal_data.get('created_at')
    ))

    cur.execute("DELETE FROM active_deals WHERE trade_id = %s", (trade_id,))
    conn.commit()
    cur.close()

def move_deal_to_history_db(trade_id, deal_data):
    """
    Move a deal from active to history in a single transaction.
    Retries once with a fresh connection on failure.
    Returns True if successful, False otherwise.
    """
    import traceback
    last_error = None

    for attempt in range(2):
        conn = None
        try:
            if attempt == 0:
                conn = get_db_connection()
            else:
                # Second attempt: bypass pool, open a brand-new connection
                conn = psycopg2.connect(DATABASE_URL)

            _execute_move_deal_to_history(conn, trade_id, deal_data)
            print(f"✅ Successfully moved deal {trade_id} to history (status: {deal_data['status']})")
            return True

        except Exception as e:
            last_error = e
            print(f"❌ Attempt {attempt+1} - Error moving deal to history: {e}")
            print(f"❌ Traceback: {traceback.format_exc()}")
            if attempt == 0:
                print(f"❌ Deal data being inserted: {deal_data}")
            try:
                if conn:
                    conn.rollback()
            except Exception:
                pass
        finally:
            if conn:
                if attempt == 0:
                    return_db_connection(conn)
                else:
                    try:
                        conn.close()
                    except Exception:
                        pass

    print(f"❌ All attempts failed for deal {trade_id}: {last_error}")
    return False

def fetch_user_lifetime_stats(user_id, username_lower):
    """
    Fetch lifetime statistics for a user from the database.
    Searches by user_id (primary) and username (fallback for old records).
    If user_id is None, searches by username only (for looking up other users).
    Returns a dict with stats or None if database unavailable.
    Falls back to JSON file if database fails.
    """
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Convert user_id to string for database comparison (if provided)
        user_id_str = str(user_id) if user_id else None
        
        # Fetch all COMPLETED deals where user is buyer or seller
        # Search by user_id first (never changes), then fallback to username (for old records)
        if user_id_str:
            # Have user_id, search by both ID and username
            cur.execute("""
                SELECT 
                    COUNT(*) as total_deals,
                    COALESCE(SUM(deal_amount), 0) as total_volume,
                    COALESCE(MAX(deal_amount), 0) as highest_deal
                FROM deal_history
                WHERE (
                    buyer_id = %s OR seller_id = %s OR
                    LOWER(buyer) = %s OR LOWER(seller) = %s
                )
                AND status = 'completed'
            """, (user_id_str, user_id_str, username_lower, username_lower))
        else:
            # No user_id, search by username only
            cur.execute("""
                SELECT 
                    COUNT(*) as total_deals,
                    COALESCE(SUM(deal_amount), 0) as total_volume,
                    COALESCE(MAX(deal_amount), 0) as highest_deal
                FROM deal_history
                WHERE (LOWER(buyer) = %s OR LOWER(seller) = %s)
                AND status = 'completed'
            """, (username_lower, username_lower))
        
        result = cur.fetchone()
        
        # Fetch ranking data - total volume per user (only completed deals)
        # Aggregate by username to combine deals with/without user_id
        cur.execute("""
            SELECT 
                LOWER(buyer) as username,
                SUM(deal_amount) as volume
            FROM deal_history
            WHERE status = 'completed'
            GROUP BY LOWER(buyer)
            UNION ALL
            SELECT 
                LOWER(seller) as username,
                SUM(deal_amount) as volume
            FROM deal_history
            WHERE status = 'completed'
            GROUP BY LOWER(seller)
        """)
        
        ranking_rows = cur.fetchall()
        
        cur.close()
        
        # Aggregate volumes per user for ranking
        user_volumes = {}
        for row in ranking_rows:
            username = row['username']
            volume = float(row['volume']) if row['volume'] else 0
            user_volumes[username] = user_volumes.get(username, 0) + volume
        
        # Sort and find rank
        sorted_users = sorted(user_volumes.items(), key=lambda x: x[1], reverse=True)
        ranking = None
        for idx, (uname, vol) in enumerate(sorted_users, 1):
            # Match by username
            if uname == username_lower:
                ranking = idx
                break
        
        # If user has no deals, show "N/A" for ranking
        if ranking is None or (result and int(result['total_deals']) == 0):
            ranking = "N/A"
        
        stats = {
            'total_deals': int(result['total_deals']) if result else 0,
            'total_volume': float(result['total_volume']) if result else 0.0,
            'highest_deal': float(result['highest_deal']) if result else 0.0,
            'ranking': ranking,
            'source': 'database'
        }
        
        print(f"📊 Fetched stats from database: {stats}")
        return stats
        
    except Exception as e:
        print(f"⚠️ Error fetching stats from database: {e}")
        print("📁 Falling back to JSON file...")
        
        # Fallback to JSON file (only count completed deals)
        global deal_history
        total_volume = 0.0
        total_deals = 0
        highest_deal = 0.0
        
        for deal in deal_history:
            # Only count completed deals, not refunded
            if deal.get('status') != 'completed':
                continue
                
            buyer = deal.get('buyer', '').lower()
            seller = deal.get('seller', '').lower()
            if buyer == username_lower or seller == username_lower:
                total_deals += 1
                total_volume += deal['deal_amount']
                if deal['deal_amount'] > highest_deal:
                    highest_deal = deal['deal_amount']
        
        # Calculate ranking from JSON (only completed deals)
        all_users_volume = {}
        for deal in deal_history:
            # Only count completed deals for ranking
            if deal.get('status') != 'completed':
                continue
                
            for participant in [deal.get('buyer'), deal.get('seller')]:
                if participant:
                    participant_lower = participant.lower()
                    all_users_volume[participant_lower] = all_users_volume.get(participant_lower, 0) + deal['deal_amount']
        
        sorted_users = sorted(all_users_volume.items(), key=lambda x: x[1], reverse=True)
        ranking = None
        for idx, (uname, vol) in enumerate(sorted_users, 1):
            if uname == username_lower:
                ranking = idx
                break
        
        # If user has no deals, show "N/A" for ranking
        if ranking is None or total_deals == 0:
            ranking = "N/A"
        
        return {
            'total_deals': total_deals,
            'total_volume': total_volume,
            'highest_deal': highest_deal,
            'ranking': ranking,
            'source': 'json_fallback'
        }
    finally:
        if conn:
            return_db_connection(conn)

async def resolve_user_id_from_username(username):
    """Resolve user ID from username using Telethon."""
    global telethon_client
    
    try:
        if not telethon_client:
            return None
        
        # Remove @ if present
        username = username.lstrip('@')
        
        # Get user by username
        user = await telethon_client.get_entity(username)
        return str(user.id)
    except Exception as e:
        print(f"⚠️ Could not resolve username {username}: {e}")
        return None

async def check_user_bio(bot, user_id):
    """Check if user has @Escrow_PagaL in their bio using Telethon with caching."""
    global telethon_client, bio_cache, bio_cache_lock
    
    try:
        # Short-circuit checks
        if not user_id:
            return False
        
        if telethon_client is None:
            return False
        
        user_id = int(user_id)
        current_time = datetime.now().timestamp()
        
        # Check cache first
        async with bio_cache_lock:
            if user_id in bio_cache:
                cached = bio_cache[user_id]
                age = current_time - cached["fetched_at"]
                if age < BIO_CACHE_TTL:
                    print(f"✅ Cache hit for user {user_id} (age: {int(age)}s)")
                    return cached["has_pagal"]
                else:
                    print(f"⏰ Cache expired for user {user_id} (age: {int(age)}s)")
        
        # Cache miss or expired - fetch from Telegram
        print(f"🔍 Fetching bio for user {user_id} via Telethon...")
        
        try:
            user_entity = await telethon_client.get_entity(user_id)
            full_user = await telethon_client(GetFullUserRequest(user_entity))
            bio = getattr(full_user.full_user, 'about', '') or ''
            
            has_pagal = "@Escrow_PagaL" in bio or "@Escrow_Pagal" in bio
            
            # Update cache
            async with bio_cache_lock:
                bio_cache[user_id] = {
                    "has_pagal": has_pagal,
                    "fetched_at": current_time
                }
            
            if has_pagal:
                print(f"✅ User {user_id} has @Escrow_PagaL in bio")
            else:
                print(f"❌ User {user_id} does NOT have @Escrow_PagaL in bio")
            
            return has_pagal
        
        except FloodWaitError as e:
            print(f"⚠️ Rate limited, waiting {e.seconds} seconds")
            await asyncio.sleep(e.seconds)
            return False
        except Exception as e:
            print(f"⚠️ Could not check bio for user {user_id}: {type(e).__name__}: {e}")
            return False
    
    except Exception as e:
        print(f"⚠️ Error in check_user_bio for user {user_id}: {e}")
        return False

async def try_get_user_id(context, chat_id, username):
    """Try to get user ID from username by checking chat members."""
    try:
        # Remove @ if present
        username = username.lstrip('@')
        
        # Try to get chat member by username
        # Note: This only works in groups/supergroups
        chat = await context.bot.get_chat(chat_id)
        
        # For private chats or channels, we can't enumerate members
        # So we'll return None
        return None
    except Exception as e:
        print(f"Could not resolve username {username}: {e}")
        return None

def parse_deal_text(text, entities=None):
    """Extract deal info from the format message."""
    # Extract just usernames - IDs will be resolved automatically
    buyer_match = re.search(r"BUYER\s*:\s*(@\w+)", text, re.IGNORECASE)
    seller_match = re.search(r"SELLER\s*:\s*(@\w+)", text, re.IGNORECASE)
    amount = re.search(r"DEAL AMOUNT\s*:\s*\$?([\d.]+)", text, re.IGNORECASE)
    
    buyer_username = buyer_match.group(1) if buyer_match else None
    seller_username = seller_match.group(1) if seller_match else None
    
    buyer_id = None
    seller_id = None
    
    # Try to extract from message entities if usernames were mentioned via Telegram's mention system
    if entities:
        for entity in entities:
            if entity.type == "text_mention" and entity.user:
                # This is when user is mentioned using the dropdown (provides user object)
                user_id = str(entity.user.id)
                offset = entity.offset
                
                # Check if this mention is near "BUYER" or "SELLER"
                context = text[max(0, offset-20):offset+20].upper()
                if "BUYER" in context and not buyer_id:
                    buyer_id = user_id
                elif "SELLER" in context and not seller_id:
                    seller_id = user_id
    
    return {
        "buyer": buyer_username,
        "buyer_id": buyer_id,
        "seller": seller_username,
        "seller_id": seller_id,
        "amount": float(amount.group(1)) if amount else None
    }

# ==========================
# /ADD COMMAND
# ==========================

async def add_deal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Triggered when admin replies with /add (received_amount)."""
    if not update.message.reply_to_message:
        await update.message.reply_text("⚠️ Please reply to a deal message that follows your format to use /add.\n\nUsage: /add <received_amount>\nExample: /add 550")
        return

    user = update.message.from_user
    print(f"DEBUG: Triggered by {user.username} (ID: {user.id})")

    if user.id not in ADMINS:
        await update.message.reply_text(f"🚫 Only authorized admins can add deals.\n\nYour ID: {user.id}")
        return

    deal_text = update.message.reply_to_message.text
    entities = update.message.reply_to_message.entities
    info = parse_deal_text(deal_text, entities)

    if not info["buyer"] or not info["seller"] or not info["amount"]:
        await update.message.reply_text("❌ Could not parse deal details. Make sure your message matches this format:\n\n"
                                        "<b>Required Format:</b>\n"
                                        "DEAL INFO : USD INR EXCHANGE\n"
                                        "BUYER : @username\n"
                                        "SELLER : @username\n"
                                        "DEAL AMOUNT : $100\n"
                                        "TIME TO COMPLETE DEAL :\n\n"
                                        "<b>Example:</b>\n"
                                        "DEAL INFO : USD INR EXCHANGE\n"
                                        "BUYER : @john\n"
                                        "SELLER : @alice\n"
                                        "DEAL AMOUNT : $500\n"
                                        "TIME TO COMPLETE DEAL :",
                                        parse_mode="HTML")
        return

    received_amount = None
    if context.args:
        try:
            received_amount = float(context.args[0])
        except (ValueError, IndexError):
            await update.message.reply_text("❌ Invalid received amount. Please provide a valid number.\n\nUsage: /add <received_amount>\nExample: /add 550")
            return
    else:
        received_amount = info["amount"]

    # Create and store temporary deal data
    trade_id = generate_trade_id()
    admin_first_name = user.first_name or ""
    admin_last_name = user.last_name or ""
    admin_full_name = f"{admin_first_name} {admin_last_name}".strip() or "Admin"
    
    active_deals[trade_id] = {
        "buyer": info["buyer"],
        "buyer_id": info["buyer_id"],
        "seller": info["seller"],
        "seller_id": info["seller_id"],
        "deal_amount": info["amount"],
        "received_amount": received_amount,
        "escrow_admin": f"@{user.username}" if user.username else f"ID:{user.id}",
        "escrow_admin_name": admin_full_name,
        "escrow_admin_id": user.id,
        "created_at": datetime.now().isoformat(),
        "source_message_id": update.message.reply_to_message.message_id
    }

    # Automatically resolve user IDs from usernames using Telethon
    buyer_id = info["buyer_id"]
    seller_id = info["seller_id"]
    
    print(f"DEBUG: Buyer username: {info['buyer']}, ID from parse: {buyer_id}")
    print(f"DEBUG: Seller username: {info['seller']}, ID from parse: {seller_id}")
    
    # Resolve buyer ID from username
    if not buyer_id and info["buyer"]:
        if telethon_client:
            buyer_id = await resolve_user_id_from_username(info["buyer"])
            print(f"DEBUG: Resolved buyer ID from username: {buyer_id}")
        else:
            print(f"⚠️ Telethon not available to resolve buyer ID from {info['buyer']}")
    
    # Resolve seller ID from username
    if not seller_id and info["seller"]:
        if telethon_client:
            seller_id = await resolve_user_id_from_username(info["seller"])
            print(f"DEBUG: Resolved seller ID from username: {seller_id}")
        else:
            print(f"⚠️ Telethon not available to resolve seller ID from {info['seller']}")
    
    # Update the active deal with resolved user IDs
    active_deals[trade_id]["buyer_id"] = buyer_id
    active_deals[trade_id]["seller_id"] = seller_id
    
    # Save deal to database immediately (before fee selection)
    # This ensures persistence even if bot restarts before fee is chosen
    save_active_deal_to_db(trade_id, active_deals[trade_id])
    
    # Check if both users have @Escrow_PagaL in their bio (run in parallel for speed)
    buyer_task = check_user_bio(context.bot, buyer_id)
    seller_task = check_user_bio(context.bot, seller_id)
    results = await asyncio.gather(buyer_task, seller_task, return_exceptions=True)
    
    # Extract results with fallback for exceptions
    buyer_has_pagal = results[0] if not isinstance(results[0], Exception) else False
    seller_has_pagal = results[1] if not isinstance(results[1], Exception) else False
    
    print(f"DEBUG: Buyer has @Escrow_PagaL: {buyer_has_pagal}")
    print(f"DEBUG: Seller has @Escrow_PagaL: {seller_has_pagal}")
    
    # Always ask for fee selection regardless of bio status
    keyboard = [
        [
            InlineKeyboardButton("Fee: 1%", callback_data=f"fee_1_{trade_id}"),
            InlineKeyboardButton("Fee: 0.7%", callback_data=f"fee_0.7_{trade_id}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_to_message.reply_text(
        "Please select the fee for this deal:",
        reply_markup=reply_markup
    )
    
    # Delete the /add command message
    try:
        await update.message.delete()
    except Exception as e:
        print(f"⚠️ Could not delete /add command message: {e}")

# ==========================
# FEE SELECTION HANDLER
# ==========================

async def fee_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Triggered when one of the fee buttons is pressed."""
    query = update.callback_query
    await query.answer()

    data = query.data.split("_")
    fee_percent = float(data[1])
    trade_id = "_".join(data[2:])  # Join remaining parts in case trade_id has underscores

    deal = active_deals.get(trade_id)
    if not deal:
        await query.edit_message_text("⚠️ Deal not found. Please try again.")
        return
    
    # Check if the user clicking is the admin who created this deal
    if query.from_user.id != deal.get("escrow_admin_id"):
        await query.answer("❌ Only the admin who created this deal can select the fee.", show_alert=True)
        return

    deal_amount = deal["deal_amount"]
    received_amount = deal.get("received_amount", deal_amount)
    fee = round(received_amount * (fee_percent / 100), 2)
    release_amount = round(received_amount - fee, 2)

    # Store final deal data
    deal["fee_percent"] = fee_percent
    deal["fee_amount"] = fee
    deal["release_amount"] = release_amount
    
    # Save deal to database
    save_active_deal_to_db(trade_id, deal)

    buyer_info = f"{deal['buyer']}"
    buyer_id = deal.get('buyer_id')
    if buyer_id:
        buyer_info += f" [{buyer_id}]"
    
    seller_info = f"{deal['seller']}"
    seller_id = deal.get('seller_id')
    if seller_id:
        seller_info += f" [{seller_id}]"
    
    msg = (
        f"💰 <b>Deal Amount:</b> ${deal_amount:.2f}\n"
        f"📤 <b>Received Amount:</b> ${received_amount:.2f}\n"
        f"📤 <b>Release/Refund Amount:</b> ${release_amount:.2f}\n"
        f"🆔 <b>Trade ID:</b> {trade_id}\n\n"
        f"<b>Continue the Deal</b>\n"
        f"Buyer: {buyer_info}\n"
        f"Seller: {seller_info}\n\n"
        f"🛡 Escrowed By: {deal['escrow_admin']}"
    )

    await query.edit_message_text(msg, parse_mode="HTML")

# ==========================
# /CLOSE COMMAND
# ==========================

async def close_deal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Triggered when admin closes/partially releases a deal.
    Usage: /close [amount]
    Example: /close 50 (partial release of $50)
    Example: /close (full release)
    """
    if not update.message.reply_to_message:
        await update.message.reply_text("⚠️ Please reply to a deal message to use /close.\n\nUsage: /close [amount]\nExample: /close 50")
        return

    user = update.message.from_user
    print(f"DEBUG: Close triggered by {user.username} (ID: {user.id})")

    if user.id not in ADMINS:
        await update.message.reply_text("🚫 Only authorized admins can close deals.")
        return

    replied_text = update.message.reply_to_message.text
    replied_message_id = update.message.reply_to_message.message_id

    # 1️⃣ Try to find Trade ID in replied message
    trade_id_match = re.search(r"#TID[A-Z0-9]+", replied_text)

    # 2️⃣ If not found, try to match by message ID
    if not trade_id_match:
        found_id = None
        for tid, deal in active_deals.items():
            if deal.get("source_message_id") == replied_message_id:
                found_id = tid
                print(f"DEBUG: Found deal {tid} by matching message_id {replied_message_id}")
                break
        
        # 3️⃣ Last resort: fallback to text matching
        if not found_id:
            for tid, deal in active_deals.items():
                if (deal["buyer"] and deal["buyer"] in replied_text) or (deal["seller"] and deal["seller"] in replied_text):
                    found_id = tid
                    print(f"⚠️ WARNING: Found deal {tid} by text matching (not message_id). This may be incorrect!")
                    break
        
        if found_id:
            trade_id = found_id
        else:
            await update.message.reply_text("❌ Could not find Trade ID in that deal.")
            return
    else:
        trade_id = trade_id_match.group(0)

    deal = active_deals.get(trade_id)
    if not deal:
        await update.message.reply_text("⚠️ No record found for this trade.")
        return

    # Parse optional partial amount
    partial_amount = None
    if context.args:
        try:
            partial_amount = float(context.args[0])
        except (ValueError, IndexError):
            await update.message.reply_text("❌ Invalid amount. Usage: /close [amount]\nExample: /close 50")
            return

    # Calculate remaining and released amounts
    current_remaining = deal.get('amount_remaining', deal.get('release_amount', deal['deal_amount']))
    total_released = deal.get('total_released', 0)
    
    # Determine how much to release
    if partial_amount is None:
        # Release all remaining
        release_this_time = current_remaining
        is_partial = False
    else:
        # Release partial amount
        if partial_amount > current_remaining:
            await update.message.reply_text(f"❌ Amount exceeds remaining balance. Remaining: ${current_remaining:.2f}")
            return
        release_this_time = partial_amount
        is_partial = True

    new_total_released = total_released + release_this_time
    new_remaining = current_remaining - release_this_time

    # Check if remaining balance is 0 - if so, close the deal
    if new_remaining <= 0:
        is_partial = False

    if is_partial:
        # Partial release - keep deal active (only if remaining > 0)
        deal['total_released'] = new_total_released
        deal['amount_remaining'] = new_remaining
        save_active_deal_to_db(trade_id, deal)
        
        msg = (
            f"⏳ Deal Still Ongoing\n\n"
            f"🆔 Trade ID: {trade_id}\n"
            f"📤 Partially Released: ${release_this_time:.2f}\n"
            f"ℹ️ Total Released: ${new_total_released:.2f}\n"
            f"💰 Amount Remaining: ${new_remaining:.2f}\n\n"
            f"Buyer: {deal['buyer']}\n"
            f"Seller: {deal['seller']}\n\n"
            f"🛡️ Escrowed By: {deal['escrow_admin']}"
        )
        await update.message.reply_to_message.reply_text(msg)
    else:
        # Full release - close the deal
        msg = (
            f"✅ <b>Deal Completed</b>\n"
            f"🆔 <b>Trade ID:</b> {trade_id}\n"
            f"📤 <b>Released:</b> ${release_this_time:.2f}\n"
            f"ℹ️ <b>Total Released:</b> ${new_total_released:.2f}\n\n"
            f"<b>Buyer:</b> {deal['buyer']}\n"
            f"<b>Seller:</b> {deal['seller']}\n\n"
            f"🛡 <b>Escrowed By:</b> {deal['escrow_admin']}\n"
        )

        await update.message.reply_to_message.reply_text(msg, parse_mode="HTML")

        # Prepare history entry
        history_entry = {
            "trade_id": trade_id,
            "buyer": deal['buyer'],
            "buyer_id": deal.get('buyer_id'),
            "seller": deal['seller'],
            "seller_id": deal.get('seller_id'),
            "deal_amount": deal['deal_amount'],
            "received_amount": deal.get('received_amount', deal['deal_amount']),
            "fee_amount": deal.get('fee_amount', 0),
            "release_amount": deal.get('release_amount', deal['deal_amount']),
            "escrow_admin": deal['escrow_admin'],
            "escrow_admin_id": deal.get('escrow_admin_id'),
            "escrow_admin_name": deal.get('escrow_admin_name', 'Admin'),
            "created_at": deal.get('created_at'),
            "status": "completed"
        }
        
        # Move deal to history in a transaction-safe manner
        db_success = move_deal_to_history_db(trade_id, history_entry)
        
        # Only remove from memory if database operation succeeded
        if db_success:
            # Save to JSON history file (for backwards compatibility)
            deal_history.append(history_entry)
            save_history()
            
            # Remove from active deals memory
            del active_deals[trade_id]
        else:
            # If database operation failed, notify admin but keep deal active
            await update.message.reply_text("⚠️ Database error occurred. Deal remains active. Please try again or contact support.")
    
    # Delete the /close command message
    try:
        await update.message.delete()
    except Exception as e:
        print(f"⚠️ Could not delete /close command message: {e}")

# ==========================
# /REFUND COMMAND
# ==========================

async def refund_deal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Triggered when admin refunds/partially refunds a deal.
    Usage: /refund [amount]
    Example: /refund 30 (partial refund of $30)
    Example: /refund (full refund)
    """
    if not update.message.reply_to_message:
        await update.message.reply_text("⚠️ Please reply to a deal message to use /refund.\n\nUsage: /refund [amount]\nExample: /refund 30")
        return

    user = update.message.from_user
    print(f"DEBUG: Refund triggered by {user.username} (ID: {user.id})")

    if user.id not in ADMINS:
        await update.message.reply_text("🚫 Only authorized admins can refund deals.")
        return

    replied_text = update.message.reply_to_message.text
    replied_message_id = update.message.reply_to_message.message_id

    # 1️⃣ Try to find Trade ID in replied message
    trade_id_match = re.search(r"#TID[A-Z0-9]+", replied_text)

    # 2️⃣ If not found, try to match by message ID
    if not trade_id_match:
        found_id = None
        for tid, deal in active_deals.items():
            if deal.get("source_message_id") == replied_message_id:
                found_id = tid
                print(f"DEBUG: Found deal {tid} by matching message_id {replied_message_id}")
                break
        
        # 3️⃣ Last resort: fallback to text matching
        if not found_id:
            for tid, deal in active_deals.items():
                if (deal["buyer"] and deal["buyer"] in replied_text) or (deal["seller"] and deal["seller"] in replied_text):
                    found_id = tid
                    print(f"⚠️ WARNING: Found deal {tid} by text matching (not message_id). This may be incorrect!")
                    break
        
        if found_id:
            trade_id = found_id
        else:
            await update.message.reply_text("❌ Could not find Trade ID in that deal.")
            return
    else:
        trade_id = trade_id_match.group(0)

    deal = active_deals.get(trade_id)
    if not deal:
        await update.message.reply_text("⚠️ No record found for this trade.")
        return

    # Parse optional partial amount
    partial_amount = None
    if context.args:
        try:
            partial_amount = float(context.args[0])
        except (ValueError, IndexError):
            await update.message.reply_text("❌ Invalid amount. Usage: /refund [amount]\nExample: /refund 30")
            return

    # Calculate remaining and refunded amounts
    current_remaining = deal.get('amount_remaining', deal.get('release_amount', deal['deal_amount']))
    total_refunded = deal.get('total_released', 0)
    
    # Determine how much to refund
    if partial_amount is None:
        # Refund all remaining
        refund_this_time = current_remaining
        is_partial = False
    else:
        # Refund partial amount
        if partial_amount > current_remaining:
            await update.message.reply_text(f"❌ Amount exceeds remaining balance. Remaining: ${current_remaining:.2f}")
            return
        refund_this_time = partial_amount
        is_partial = True

    new_total_refunded = total_refunded + refund_this_time
    new_remaining = current_remaining - refund_this_time

    # Check if remaining balance is 0 - if so, close the deal
    if new_remaining <= 0:
        is_partial = False

    if is_partial:
        # Partial refund - keep deal active (only if remaining > 0)
        deal['total_released'] = new_total_refunded
        deal['amount_remaining'] = new_remaining
        save_active_deal_to_db(trade_id, deal)
        
        msg = (
            f"⏳ Deal Still Ongoing\n\n"
            f"🆔 Trade ID: {trade_id}\n"
            f"📤 Partially Refunded: ${refund_this_time:.2f}\n"
            f"ℹ️ Total Refunded: ${new_total_refunded:.2f}\n"
            f"💰 Amount Remaining: ${new_remaining:.2f}\n\n"
            f"Buyer: {deal['buyer']}\n"
            f"Seller: {deal['seller']}\n\n"
            f"🛡️ Escrowed By: {deal['escrow_admin']}"
        )
        await update.message.reply_to_message.reply_text(msg)
    else:
        # Full refund - close the deal
        msg = (
            f"✅ <b>Deal Refunded</b>\n"
            f"🆔 <b>Trade ID:</b> {trade_id}\n"
            f"📤 <b>Refunded:</b> ${refund_this_time:.2f}\n"
            f"ℹ️ <b>Total Refunded:</b> ${new_total_refunded:.2f}\n\n"
            f"<b>Buyer:</b> {deal['buyer']}\n"
            f"<b>Seller:</b> {deal['seller']}\n\n"
            f"🛡 <b>Escrowed By:</b> {deal['escrow_admin']}\n"
        )

        await update.message.reply_to_message.reply_text(msg, parse_mode="HTML")

        # Prepare history entry
        history_entry = {
            "trade_id": trade_id,
            "buyer": deal['buyer'],
            "buyer_id": deal.get('buyer_id'),
            "seller": deal['seller'],
            "seller_id": deal.get('seller_id'),
            "deal_amount": deal['deal_amount'],
            "received_amount": deal.get('received_amount', deal['deal_amount']),
            "fee_amount": deal.get('fee_amount', 0),
            "release_amount": deal.get('release_amount', deal['deal_amount']),
            "escrow_admin": deal['escrow_admin'],
            "escrow_admin_id": deal.get('escrow_admin_id'),
            "escrow_admin_name": deal.get('escrow_admin_name', 'Admin'),
            "created_at": deal.get('created_at'),
            "status": "refunded"
        }
        
        # Move deal to history in a transaction-safe manner
        db_success = move_deal_to_history_db(trade_id, history_entry)
        
        # Only remove from memory if database operation succeeded
        if db_success:
            # Save to JSON history file (for backwards compatibility)
            deal_history.append(history_entry)
            save_history()
            
            # Remove from active deals memory
            del active_deals[trade_id]
        else:
            # If database operation failed, notify admin but keep deal active
            await update.message.reply_text("⚠️ Database error occurred. Deal remains active. Please try again or contact support.")
    
    # Delete the /refund command message
    try:
        await update.message.delete()
    except Exception as e:
        print(f"⚠️ Could not delete /refund command message: {e}")

# ==========================
# /ACTIVE_DEALS COMMAND
# ==========================

async def show_active_deals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show all currently active deals."""
    user = update.message.from_user
    print(f"DEBUG: Active deals requested by {user.username} (ID: {user.id})")

    if user.id not in ADMINS:
        await update.message.reply_text("🚫 Only authorized admins can view active deals.")
        return

    if not active_deals:
        await update.message.reply_text("📭 No active deals at the moment.")
        return

    msg = "📋 **Active Deals**\n\n"
    
    for trade_id, deal in active_deals.items():
        # Escape Markdown special characters in usernames
        buyer_escaped = escape_markdown(deal['buyer'])
        buyer_info = f"{buyer_escaped}"
        if deal.get('buyer_id'):
            buyer_info += f" [{deal['buyer_id']}]"
        
        seller_escaped = escape_markdown(deal['seller'])
        seller_info = f"{seller_escaped}"
        if deal.get('seller_id'):
            seller_info += f" [{deal['seller_id']}]"
        
        escrow_admin_escaped = escape_markdown(deal['escrow_admin'])
        
        msg += f"🆔 **{trade_id}**\n"
        msg += f"👤 Buyer: {buyer_info}\n"
        msg += f"👤 Seller: {seller_info}\n"
        msg += f"💰 Deal Amount: ${deal['deal_amount']:.2f}\n"
        
        received_amount = deal.get('received_amount', deal['deal_amount'])
        if received_amount != deal['deal_amount']:
            msg += f"📤 Received Amount: ${received_amount:.2f}\n"
        
        if "fee_percent" in deal:
            msg += f"💵 Fee: {deal['fee_percent']}% (${deal['fee_amount']:.2f})\n"
            msg += f"📤 Release Amount: ${deal['release_amount']:.2f}\n"
        else:
            msg += f"⏳ Status: Awaiting fee selection\n"
        
        msg += f"🛡 Escrowed By: {escrow_admin_escaped}\n"
        msg += "─────────────────\n\n"

    await update.message.reply_text(msg, parse_mode="Markdown")

# ==========================
# /STATS COMMAND
# ==========================

async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show lifetime user statistics for escrow deals.
    Usage: /stats - Show your own stats
           /stats @username - Show another user's stats
    """
    user = update.message.from_user
    
    # Check if a username was provided as argument
    target_username = None
    target_user_id = None
    
    if context.args and len(context.args) > 0:
        # User wants to check someone else's stats
        target_username = context.args[0]
        if not target_username.startswith('@'):
            target_username = f"@{target_username}"
        target_username_lower = target_username.lower()
        
        print(f"DEBUG: Stats requested by {user.username} for {target_username}")
        
        # We don't have the target user's ID, so we'll search by username only
        stats = fetch_user_lifetime_stats(None, target_username_lower)
    else:
        # User wants to check their own stats
        username = f"@{user.username}" if user.username else None
        
        if not username:
            await update.message.reply_text("⚠️ You need a username to use this command. Please set a username in Telegram settings.")
            return
        
        print(f"DEBUG: Stats requested by {user.username} (ID: {user.id})")
        print(f"DEBUG: Looking for user_id: {user.id}, username: {username}")
        
        username_lower = username.lower()
        target_username = username
        target_username_lower = username_lower
        target_user_id = user.id
        
        # Fetch lifetime stats from database (searches by user_id + username for backward compatibility)
        stats = fetch_user_lifetime_stats(target_user_id, target_username_lower)
    
    # Count ongoing deals from active_deals (search by user_id + username)
    ongoing_deals = 0
    ongoing_volume = 0.0
    for trade_id, deal in active_deals.items():
        buyer = deal.get('buyer', '').lower()
        seller = deal.get('seller', '').lower()
        
        is_match = False
        if target_user_id:
            # If we have user_id, match by both ID and username
            user_id_str = str(target_user_id)
            buyer_id = str(deal.get('buyer_id', ''))
            seller_id = str(deal.get('seller_id', ''))
            if buyer_id == user_id_str or seller_id == user_id_str or buyer == target_username_lower or seller == target_username_lower:
                is_match = True
        else:
            # If we don't have user_id (looking up someone else), match by username only
            if buyer == target_username_lower or seller == target_username_lower:
                is_match = True
        
        if is_match:
            ongoing_deals += 1
            # Ensure deal_amount is float (could be string from JSON)
            deal_amount = deal.get('deal_amount', 0)
            ongoing_volume += float(deal_amount) if deal_amount else 0.0
    
    # Calculate total volume (completed + ongoing)
    total_volume = stats['total_volume'] + ongoing_volume
    
    # Format message
    ranking_display = f"#{stats['ranking']}" if stats['ranking'] != "N/A" else "N/A"
    
    # Escape Markdown special characters in username
    username_escaped = escape_markdown(target_username)
    
    msg = (
        f"📊 **Participant Stats for {username_escaped}**\n\n"
        f"👑 Ranking: {ranking_display}\n"
        f"📈 Total Volume: ${total_volume:.2f}\n"
        f"🔢 Completed Deals: {stats['total_deals']}\n"
        f"⏳ Ongoing Deals: {ongoing_deals}\n"
        f"⚡ Highest Deal: ${stats['highest_deal']:.2f}\n\n"
        f"📊 Always use @Escrow\\_Pagal for safer transactions!"
    )
    
    await update.message.reply_text(msg, parse_mode="Markdown")

# ==========================
# /ADMINWISE COMMAND
# ==========================

async def adminwise_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show daily escrow statistics for all admins."""
    user_id = update.message.from_user.id
    if user_id not in ADMINS:
        await update.message.reply_text("❌ Only admins can use this command.")
        return
    
    today = datetime.now().date()
    
    admin_stats = {}
    
    # Calculate stats from active deals (created today)
    for trade_id, deal in active_deals.items():
        created_at = deal.get('created_at')
        if not created_at:
            continue
        
        try:
            deal_date = datetime.fromisoformat(created_at).date()
            if deal_date == today:
                admin_id = deal.get('escrow_admin_id')
                admin_name = deal.get('escrow_admin_name', 'Admin')
                amount = deal.get('deal_amount', 0)
                
                if admin_id:
                    if admin_id not in admin_stats:
                        admin_stats[admin_id] = {
                            'name': admin_name,
                            'total_held': 0,
                            'deals_count': 0
                        }
                    admin_stats[admin_id]['total_held'] += amount
                    admin_stats[admin_id]['deals_count'] += 1
        except (ValueError, AttributeError):
            continue
    
    # Calculate stats from completed deals ONLY (created today, exclude refunded)
    # Use database for accurate stats
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Fetch completed deals from today
        cur.execute("""
            SELECT escrow_admin_id, escrow_admin_name, deal_amount
            FROM deal_history
            WHERE DATE(created_at) = %s
            AND status = 'completed'
        """, (today,))
        
        completed_deals = cur.fetchall()
        
        for deal in completed_deals:
            admin_id = deal.get('escrow_admin_id')
            admin_name = deal.get('escrow_admin_name', 'Admin')
            amount = deal.get('deal_amount', 0)
            
            if admin_id:
                if admin_id not in admin_stats:
                    admin_stats[admin_id] = {
                        'name': admin_name,
                        'total_held': 0,
                        'deals_count': 0
                    }
                admin_stats[admin_id]['total_held'] += amount
                admin_stats[admin_id]['deals_count'] += 1
    
    except Exception as e:
        print(f"⚠️ Error fetching completed deals from database: {e}")
        # Fallback to JSON file (but filter by status='completed')
        for deal in deal_history:
            created_at = deal.get('created_at')
            status = deal.get('status')
            if not created_at or status != 'completed':  # Only count completed, not refunded
                continue
            
            try:
                deal_date = datetime.fromisoformat(created_at).date()
                if deal_date == today:
                    admin_id = deal.get('escrow_admin_id')
                    admin_name = deal.get('escrow_admin_name', 'Admin')
                    amount = deal.get('deal_amount', 0)
                    
                    if admin_id:
                        if admin_id not in admin_stats:
                            admin_stats[admin_id] = {
                                'name': admin_name,
                                'total_held': 0,
                                'deals_count': 0
                            }
                        admin_stats[admin_id]['total_held'] += amount
                        admin_stats[admin_id]['deals_count'] += 1
            except (ValueError, AttributeError):
                continue
    finally:
        if conn:
            return_db_connection(conn)
    
    if not admin_stats:
        await update.message.reply_text("📭 No deals created today yet.")
        return
    
    # Sort by total held amount
    sorted_admins = sorted(admin_stats.items(), key=lambda x: x[1]['total_held'], reverse=True)
    
    message = f"📊 **Admin Volume Today ({today.strftime('%d %b %Y')})**\n\n"
    
    for admin_id, stats in sorted_admins:
        # Escape Markdown special characters in admin names
        admin_name_escaped = escape_markdown(stats['name'])
        message += f"**👤 {admin_name_escaped}: ${stats['total_held']:,.2f}**\n"
    
    total_held = sum(s['total_held'] for s in admin_stats.values())
    
    message += f"\n**💰 Total Today: ${total_held:,.2f}**"
    
    await update.message.reply_text(message, parse_mode='Markdown')

# ==========================
# TRIGGER BOT FUNCTIONS
# ==========================

def log_trigger_to_db(user_id, username, server, status="started", token_id=None):
    """Log trigger event to database"""
    try:
        conn = get_db_connection()
        if not conn:
            return
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO trigger_history (user_id, username, server, status, token_id) VALUES (%s, %s, %s, %s, %s)",
            (user_id, username, server, status, token_id)
        )
        conn.commit()
        cur.close()
    except Exception as e:
        logger.warning(f"⚠️ Failed to log trigger: {e}")

def log_active_deal_to_db(token_id, user_id, username, server, deal_msg_id=None, deal_info_msg_id=None):
    """Log active deal to database"""
    try:
        conn = get_db_connection()
        if not conn:
            return
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO trigger_active_deals (token_id, user_id, username, server, status, deal_msg_id, deal_info_msg_id) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (token_id, user_id, username, server, "active", deal_msg_id, deal_info_msg_id)
        )
        conn.commit()
        cur.close()
    except Exception as e:
        logger.warning(f"⚠️ Failed to log active deal: {e}")

def load_trigger_history_from_db(user_id):
    """Load trigger history from database for rate limiting"""
    try:
        conn = get_db_connection()
        if not conn:
            return []
        cur = conn.cursor()
        cutoff_time = datetime.now().timestamp() - TRIGGER_WINDOW
        cur.execute(
            "SELECT EXTRACT(EPOCH FROM triggered_at) FROM trigger_history WHERE user_id = %s AND triggered_at > to_timestamp(%s) AND status = %s ORDER BY triggered_at DESC LIMIT %s",
            (user_id, cutoff_time, "started", TRIGGER_LIMIT)
        )
        timestamps = [float(row[0]) for row in cur.fetchall()]
        cur.close()
        return timestamps
    except Exception as e:
        logger.warning(f"⚠️ Failed to load trigger history: {e}")
        return []

async def check_rate_limit(user_id, server):
    """Check if user can trigger this server (rate limiting)"""
    if user_id in SPECIAL_USERS:
        if server in SPECIAL_USERS[user_id]:
            return True, 0
    
    timestamps = load_trigger_history_from_db(user_id)
    
    if len(timestamps) < TRIGGER_LIMIT:
        return True, 0
    
    oldest_trigger = min(timestamps)
    wait_until = oldest_trigger + TRIGGER_WINDOW
    wait_seconds = int(wait_until - datetime.now().timestamp())
    wait_days = max(1, (wait_seconds + 86399) // 86400)
    
    return False, wait_days

async def init_userbots():
    """Initialize all userbot clients"""
    from telethon.sessions import StringSession
    from telethon import functions
    
    clients_config = [
        ("client_1", CLIENT_1_SESSION),
        ("client_2", CLIENT_2_SESSION),
        ("client_3", CLIENT_3_SESSION),
        ("client_4", CLIENT_4_SESSION),
        ("client_5", CLIENT_5_SESSION),
        ("client_6", CLIENT_6_SESSION),
        ("client_7", CLIENT_7_SESSION),
        ("client_8", CLIENT_8_SESSION),
    ]
    
    if not API_ID or not API_HASH:
        logger.warning("⚠️ API credentials not set - userbots disabled")
        return
    
    for client_name, session_str in clients_config:
        if not session_str:
            continue
        
        try:
            client = TelegramClient(StringSession(session_str), int(API_ID), API_HASH)
            await client.connect()
            
            if await client.is_user_authorized():
                userbot_clients[client_name] = client
                logger.info(f"✅ {client_name} connected")
            else:
                logger.warning(f"❌ {client_name}: Not authorized")
        except Exception as e:
            logger.warning(f"⚠️ {client_name} init failed: {e}")

# ==========================
# TRIGGER BOT COMMANDS
# ==========================

async def trigger_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /trigger command - show server selection"""
    user_id = update.effective_user.id
    
    if user_id != TRIGGER_USER_ID:
        await update.message.reply_text("❌ You don't have permission!")
        return
    
    pending_server_selection[user_id] = time.time()
    
    keyboard = [
        [InlineKeyboardButton("✅ server 1", callback_data="server_1"),
         InlineKeyboardButton("✅ server 2", callback_data="server_2")],
        [InlineKeyboardButton("✅ server 3", callback_data="server_3")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text("Please Choose The Server", reply_markup=reply_markup)

async def server_selection_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle server selection button press"""
    query = update.callback_query
    user_id = query.from_user.id
    
    if query.data not in SERVERS:
        await query.answer("Invalid server", show_alert=True)
        return
    
    if user_id not in pending_server_selection:
        await query.answer("❌ You didn't trigger /trigger!", show_alert=True)
        return
    
    await query.answer()
    server_choice = query.data
    
    allowed, wait_days = await check_rate_limit(user_id, server_choice)
    if not allowed:
        await query.edit_message_text(
            text=f"⏱️ Rate limit exceeded!\n\nPlease wait {wait_days} more day(s)."
        )
        del pending_server_selection[user_id]
        return
    
    del pending_server_selection[user_id]
    
    token_id = str(uuid.uuid4())[:8].upper()
    username = query.from_user.username or f"User {user_id}"
    
    await query.edit_message_text(text=f"Server Selected: {server_choice}")
    instant_reply = f"*Deal Started*\nInitiator - [ @{username} ]\nServer - [ {server_choice} ]\nToken Id - `{token_id}`"
    await query.message.reply_text(instant_reply, parse_mode='Markdown')
    
    log_trigger_to_db(user_id, username, server_choice, "started", token_id)
    
    asyncio.create_task(execute_deal_sequence(update, context, server_choice, token_id, username, user_id))

async def execute_deal_sequence(update: Update, context: ContextTypes.DEFAULT_TYPE, 
                               server_choice: str, token_id: str, username: str, user_id: int):
    """Execute the deal sequence for chosen server"""
    try:
        from telethon import functions
        
        server_config = SERVERS.get(server_choice)
        if not server_config:
            await update.callback_query.message.reply_text("❌ Invalid server selected!")
            return
        
        if not TARGET_GROUP_ID:
            await update.callback_query.message.reply_text("⚠️ Target group not configured")
            return
        
        primary_client = userbot_clients.get(server_config["clients"][0])
        if not primary_client:
            await update.callback_query.message.reply_text("❌ Clients not connected!")
            return
        
        if INVITE_LINK_HASH:
            try:
                await primary_client(functions.messages.ImportChatInviteRequest(hash=INVITE_LINK_HASH))
                logger.info(f"✅ Join request sent")
            except Exception as e:
                logger.warning(f"⚠️ Join attempt: {e}")
        
        await asyncio.sleep(3)
        
        steps = server_config["steps"]
        for step_num, message in steps.items():
            try:
                msg = await primary_client.send_message(TARGET_GROUP_ID, message)
                log_active_deal_to_db(token_id, user_id, username, server_choice, msg.id, msg.id)
                await asyncio.sleep(5)
            except Exception as e:
                logger.error(f"❌ Step {step_num} failed: {e}")
                await update.callback_query.message.reply_text(f"❌ Sequence cancelled - Step {step_num} failed")
                return
        
        log_trigger_to_db(user_id, username, server_choice, "completed", token_id)
        await update.callback_query.message.reply_text(
            f"✅ Deal sequence completed!\nToken Id - `{token_id}`",
            parse_mode='Markdown'
        )
        
    except Exception as e:
        logger.error(f"❌ Deal sequence error: {e}")

async def triggers_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View your trigger history"""
    user_id = update.effective_user.id
    
    if user_id != TRIGGER_USER_ID:
        await update.message.reply_text("❌ You don't have permission!")
        return
    
    try:
        conn = get_db_connection()
        if not conn:
            await update.message.reply_text("❌ Database unavailable")
            return
        
        cur = conn.cursor()
        cur.execute(
            "SELECT server, status, token_id, triggered_at FROM trigger_history WHERE user_id = %s ORDER BY triggered_at DESC LIMIT 20",
            (user_id,)
        )
        rows = cur.fetchall()
        cur.close()
        
        if not rows:
            await update.message.reply_text("📭 No trigger history found")
            return
        
        message = "📋 Your Trigger History:\n\n"
        for server, status, token_id, triggered_at in rows:
            message += f"🔗 {server} - {status}\n💾 {token_id}\n📅 {triggered_at}\n\n"
        
        await update.message.reply_text(message)
    except Exception as e:
        logger.error(f"Error fetching trigger history: {e}")

async def running_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View active deals"""
    user_id = update.effective_user.id
    
    if user_id != TRIGGER_USER_ID:
        await update.message.reply_text("❌ You don't have permission!")
        return
    
    try:
        conn = get_db_connection()
        if not conn:
            await update.message.reply_text("❌ Database unavailable")
            return
        
        cur = conn.cursor()
        cur.execute(
            "SELECT token_id, username, server, status, created_at FROM trigger_active_deals WHERE status = %s ORDER BY created_at DESC",
            ("active",)
        )
        rows = cur.fetchall()
        cur.close()
        
        if not rows:
            await update.message.reply_text("📭 No active deals")
            return
        
        message = "🔄 Active Deals:\n\n"
        for token_id, username, server, status, created_at in rows:
            message += f"💾 {token_id}\n👤 @{username}\n🖥️ {server}\n📅 {created_at}\n\n"
        
        await update.message.reply_text(message)
    except Exception as e:
        logger.error(f"Error fetching active deals: {e}")

async def complete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Complete a deal /com <token_id>"""
    user_id = update.effective_user.id
    
    if user_id != TRIGGER_USER_ID:
        await update.message.reply_text("❌ You don't have permission!")
        return
    
    if not context.args:
        await update.message.reply_text("❌ Usage: /com <token_id>")
        return
    
    token_id = context.args[0]
    
    try:
        conn = get_db_connection()
        if not conn:
            await update.message.reply_text("❌ Database unavailable")
            return
        
        cur = conn.cursor()
        cur.execute(
            "UPDATE trigger_active_deals SET status = %s, completed_at = CURRENT_TIMESTAMP WHERE token_id = %s",
            ("completed", token_id)
        )
        conn.commit()
        cur.close()
        
        if cur.rowcount > 0:
            await update.message.reply_text(f"✅ Deal {token_id} completed!")
        else:
            await update.message.reply_text(f"❌ Deal {token_id} not found")
    except Exception as e:
        logger.error(f"Error completing deal: {e}")

# ==========================
# MAIN FUNCTION
# ==========================

def main():
    # Load deal history on startup (for backwards compatibility)
    load_history()
    
    # Load active deals from database
    load_active_deals_from_db()
    
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    # Escrow bot handlers
    app.add_handler(CommandHandler("add", add_deal))
    app.add_handler(CallbackQueryHandler(fee_selected, pattern=r"^fee_"))
    app.add_handler(CommandHandler("close", close_deal))
    app.add_handler(CommandHandler("refund", refund_deal))
    app.add_handler(CommandHandler("active_deals", show_active_deals))
    app.add_handler(CommandHandler("stats", show_stats))
    app.add_handler(CommandHandler("adminwise", adminwise_command))
    
    # Trigger bot handlers
    app.add_handler(CommandHandler("trigger", trigger_command))
    app.add_handler(CommandHandler("triggers", triggers_command))
    app.add_handler(CommandHandler("running", running_command))
    app.add_handler(CommandHandler("com", complete_command))
    app.add_handler(CallbackQueryHandler(server_selection_callback, pattern=r"^server_"))

    print("✅ Bot is running...")
    app.run_polling()

if __name__ == "__main__":
    import asyncio
    # Initialize Telethon before starting bot
    asyncio.run(initialize_telethon())
    main()
