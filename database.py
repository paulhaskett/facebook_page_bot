import sqlite3
import json
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "dashboard.db")

# ---- Encryption for API keys ----
# Uses Fernet symmetric encryption. Key from env var FB_ENCRYPT_KEY.
# Generate key: python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

def _get_encrypt_key():
    """Get encryption key from environment."""
    key = os.environ.get("FB_ENCRYPT_KEY", "")
    if not key:
        # Fallback: try to read from .env file
        env_path = "/opt/data/.env"
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    if line.strip().startswith("FB_ENCRYPT_KEY="):
                        key = line.strip().split("=", 1)[1].strip()
                        break
    return key

def encrypt_key(plain_key):
    """Encrypt an API key for storage. Returns encrypted string or plaintext if no key configured."""
    if not plain_key:
        return ""
    enc_key = _get_encrypt_key()
    if not enc_key:
        # No encryption key configured — store plaintext (not ideal but functional)
        return plain_key
    try:
        from cryptography.fernet import Fernet
        f = Fernet(enc_key.encode() if isinstance(enc_key, str) else enc_key)
        return f.encrypt(plain_key.encode()).decode()
    except Exception:
        return plain_key

def decrypt_key(encrypted_key):
    """Decrypt an API key for use. Returns plaintext string."""
    if not encrypted_key:
        return ""
    enc_key = _get_encrypt_key()
    if not enc_key:
        return encrypted_key
    try:
        from cryptography.fernet import Fernet
        f = Fernet(enc_key.encode() if isinstance(enc_key, str) else enc_key)
        return f.decrypt(encrypted_key.encode()).decode()
    except Exception:
        return encrypted_key

def mask_key(key):
    """Mask an API key for display. Shows first 4 and last 3 chars."""
    if not key or len(key) < 10:
        return "..."
    return key[:4] + "..." + key[-3:]

def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db

def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            website TEXT DEFAULT '',
            page_id TEXT NOT NULL,
            page_token TEXT NOT NULL,
            user_token TEXT DEFAULT '',
            active INTEGER DEFAULT 1,
            paused INTEGER DEFAULT 0,
            created_at TEXT DEFAULT '',
            post_settings TEXT DEFAULT '{}',
            personality_id INTEGER DEFAULT NULL,
            personality_overrides TEXT DEFAULT '{}',
            brand_style TEXT DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS personalities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            tone TEXT DEFAULT '',
            emoji_level TEXT DEFAULT 'medium',
            post_style TEXT DEFAULT '',
            cta_style TEXT DEFAULT '',
            content_weights TEXT DEFAULT '{}',
            sample_phrases TEXT DEFAULT '[]',
            created_at TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS content_pools (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER DEFAULT NULL,
            personality_id INTEGER DEFAULT NULL,
            name TEXT NOT NULL,
            content_type TEXT DEFAULT 'general',
            message TEXT NOT NULL,
            hashtags TEXT DEFAULT '',
            link_comment TEXT DEFAULT '',
            enabled INTEGER DEFAULT 1,
            created_at TEXT DEFAULT '',
            FOREIGN KEY (client_id) REFERENCES clients(id),
            FOREIGN KEY (personality_id) REFERENCES personalities(id)
        );

        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER,
            post_id TEXT,
            message TEXT,
            content_type TEXT,
            link TEXT DEFAULT '',
            likes INTEGER DEFAULT 0,
            comments_count INTEGER DEFAULT 0,
            shares INTEGER DEFAULT 0,
            posted_at TEXT DEFAULT '',
            FOREIGN KEY (client_id) REFERENCES clients(id)
        );

        CREATE TABLE IF NOT EXISTS replies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER,
            post_id TEXT,
            comment_id TEXT,
            commenter TEXT,
            comment_text TEXT,
            reply_text TEXT,
            replied_at TEXT DEFAULT '',
            FOREIGN KEY (client_id) REFERENCES clients(id)
        );
    """)

    # Seed default personalities if none exist
    count = db.execute("SELECT COUNT(*) FROM personalities").fetchone()[0]
    if count == 0:
        seed_personalities(db)

    db.commit()
    db.close()


def seed_personalities(db):
    """Seed the database with default personality presets."""
    now = datetime.now().isoformat()
    personalities = [
        {
            "name": "Professional & Helpful",
            "description": "Clean, knowledgeable, trustworthy. Good for web dev, agencies, B2B services.",
            "tone": "professional friendly knowledgeable",
            "emoji_level": "low",
            "post_style": "tips and insights, no hard sell, soft CTA at end",
            "cta_style": "subtle — 'drop us a message if you need a hand'",
            "content_weights": {"tech_tip": 35, "engagement": 25, "story": 20, "promo": 10, "myth": 10},
            "sample_phrases": [
                "Here's something most people don't realise...",
                "We see this a lot with small businesses...",
                "Quick tip that could save you a headache...",
                "Not unusual — we come across this regularly..."
            ]
        },
        {
            "name": "Friendly & Casual",
            "description": "Warm, chatty, approachable. Good for local services, trades, community businesses.",
            "tone": "warm chatty down-to-earth",
            "emoji_level": "medium",
            "post_style": "conversational stories, real examples, relatable tone",
            "cta_style": "casual — 'give us a bell' or 'drop us a message'",
            "content_weights": {"story": 30, "engagement": 30, "tech_tip": 15, "promo": 15, "myth": 10},
            "sample_phrases": [
                "Right, quick story for you...",
                "Had a client come to us the other day...",
                "This comes up more than you'd think...",
                "Bit of a pet hate of ours, but..."
            ]
        },
        {
            "name": "Fun & Energetic",
            "description": "Upbeat, playful, lifestyle feel. Good for leisure, entertainment, food, bands, events.",
            "tone": "upbeat fun enthusiastic",
            "emoji_level": "high",
            "post_style": "short punchy posts, excitement, FOMO, emojis for emphasis not decoration",
            "cta_style": "energetic — 'tag someone who needs this' or 'get yours booked'",
            "content_weights": {"engagement": 35, "story": 25, "promo": 25, "myth": 5, "tech_tip": 10},
            "sample_phrases": [
                "This right here is why we love what we do...",
                "Nothing beats that feeling when...",
                "Who else has been waiting for this?",
                "Absolute belter of a day for it..."
            ]
        },
        {
            "name": "Bold & Direct",
            "description": "Confident, no-nonsense, cuts through the noise. Good for gyms, personal trainers, competitive industries.",
            "tone": "confident direct no-nonsense",
            "emoji_level": "low",
            "post_style": "short statements, challenges, strong opinions, motivational",
            "cta_style": "direct — 'link in bio' or 'DM us to get started'",
            "content_weights": {"myth": 25, "engagement": 25, "promo": 25, "story": 15, "tech_tip": 10},
            "sample_phrases": [
                "Let's be honest about this...",
                "Stop doing this right now...",
                "The truth nobody tells you...",
                "Most people get this wrong..."
            ]
        },
        {
            "name": "Creative & Quirky",
            "description": "Artistic, unique, personality-driven. Good for bands, artists, designers, creative businesses.",
            "tone": "creative quirky artistic",
            "emoji_level": "medium",
            "post_style": "atmospheric, behind-the-scenes, personality-first, less selling more sharing",
            "cta_style": "soft — 'check it out if you're curious' or 'link in comments'",
            "content_weights": {"story": 35, "engagement": 25, "promo": 15, "myth": 10, "tech_tip": 15},
            "sample_phrases": [
                "Been working on something we're proper excited about...",
                "Behind the scenes of...",
                "This one means a lot to us...",
                "Not your usual post but..."
            ]
        },
        {
            "name": "Luxury & Aspirational",
            "description": "Premium feel, polished, exclusive. Good for high-end services, spas, boutique, premium products.",
            "tone": "polished premium refined",
            "emoji_level": "low",
            "post_style": "elegant descriptions, focus on experience and quality, longer-form",
            "cta_style": "exclusive — 'enquire today' or 'limited availability'",
            "content_weights": {"story": 30, "promo": 30, "engagement": 15, "myth": 10, "tech_tip": 15},
            "sample_phrases": [
                "There's something special about...",
                "We believe the details make the difference...",
                "Crafted with care...",
                "For those who appreciate the finer things..."
            ]
        },
    ]

    for p in personalities:
        db.execute(
            """INSERT INTO personalities 
            (name, description, tone, emoji_level, post_style, cta_style, content_weights, sample_phrases, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (p["name"], p["description"], p["tone"], p["emoji_level"], p["post_style"],
             p["cta_style"], json.dumps(p["content_weights"]), json.dumps(p["sample_phrases"]), now)
        )


def add_client(name, page_id, page_token, category="", notes="", website="", post_settings=None, personality_id=None, brand_style=None):
    db = get_db()
    settings = json.dumps(post_settings or {
        "posts_per_day": 3,
        "morning_hour": 9,
        "lunch_hour": 13,
        "evening_hour": 19,
        "content_mix": {"tech_tip": 40, "engagement": 30, "promo": 30}
    })
    db.execute(
        "INSERT INTO clients (name, category, notes, website, page_id, page_token, active, paused, created_at, post_settings, personality_id, brand_style) VALUES (?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?, ?)",
        (name, category, notes, website, page_id, page_token, datetime.now().isoformat(), settings, personality_id, json.dumps(brand_style or {}))
    )
    db.commit()
    client_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    db.close()
    return client_id


def get_clients():
    db = get_db()
    rows = db.execute("SELECT * FROM clients ORDER BY name").fetchall()
    clients = []
    for row in rows:
        c = dict(row)
        c["post_settings"] = json.loads(c.get("post_settings", "{}"))
        c["personality_overrides"] = json.loads(c.get("personality_overrides", "{}"))
        c["brand_style"] = json.loads(c.get("brand_style", "{}"))
        c["active"] = bool(c["active"])
        c["paused"] = bool(c["paused"])
        clients.append(c)
    db.close()
    return clients


def get_client(client_id):
    db = get_db()
    row = db.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
    if not row:
        db.close()
        return None
    c = dict(row)
    c["post_settings"] = json.loads(c.get("post_settings", "{}"))
    c["personality_overrides"] = json.loads(c.get("personality_overrides", "{}"))
    c["brand_style"] = json.loads(c.get("brand_style", "{}"))
    c["active"] = bool(c["active"])
    c["paused"] = bool(c["paused"])
    db.close()
    return c


def update_client(client_id, **kwargs):
    db = get_db()
    allowed = ["name", "category", "notes", "website", "page_id", "page_token", "user_token", "active", "paused", "personality_id", "brand_style", "ai_replies_enabled", "ai_daily_limit", "ai_provider", "ai_api_key", "ai_model", "ai_base_url"]
    sets = []
    vals = []
    for k, v in kwargs.items():
        if k in allowed:
            sets.append(f"{k} = ?")
            vals.append(v)
        elif k == "post_settings":
            sets.append("post_settings = ?")
            vals.append(json.dumps(v))
        elif k == "personality_overrides":
            sets.append("personality_overrides = ?")
            vals.append(json.dumps(v))
        elif k == "brand_style":
            sets.append("brand_style = ?")
            vals.append(json.dumps(v))
    if sets:
        vals.append(client_id)
        db.execute(f"UPDATE clients SET {', '.join(sets)} WHERE id = ?", vals)
        db.commit()
    db.close()


def delete_client(client_id):
    db = get_db()
    db.execute("DELETE FROM posts WHERE client_id = ?", (client_id,))
    db.execute("DELETE FROM replies WHERE client_id = ?", (client_id,))
    db.execute("DELETE FROM content_pools WHERE client_id = ?", (client_id,))
    db.execute("DELETE FROM clients WHERE id = ?", (client_id,))
    db.commit()
    db.close()


def toggle_pause(client_id):
    db = get_db()
    row = db.execute("SELECT paused FROM clients WHERE id = ?", (client_id,)).fetchone()
    if row:
        new_val = 0 if row["paused"] else 1
        db.execute("UPDATE clients SET paused = ? WHERE id = ?", (new_val, client_id))
        db.commit()
        db.close()
        return bool(new_val)
    db.close()
    return None


def log_post(client_id, post_id, message, content_type, link=""):
    db = get_db()
    db.execute(
        "INSERT INTO posts (client_id, post_id, message, content_type, link, posted_at) VALUES (?, ?, ?, ?, ?, ?)",
        (client_id, post_id, message, content_type, link, datetime.now().isoformat())
    )
    db.commit()
    db.close()


def get_recent_posts(client_id, limit=15):
    db = get_db()
    rows = db.execute("SELECT * FROM posts WHERE client_id = ? ORDER BY posted_at DESC LIMIT ?", (client_id, limit)).fetchall()
    db.close()
    return [dict(r) for r in rows]


def get_posts(client_id=None, limit=50):
    db = get_db()
    if client_id:
        rows = db.execute("SELECT * FROM posts WHERE client_id = ? ORDER BY posted_at DESC LIMIT ?", (client_id, limit)).fetchall()
    else:
        rows = db.execute("SELECT posts.*, clients.name as client_name FROM posts JOIN clients ON posts.client_id = clients.id ORDER BY posted_at DESC LIMIT ?", (limit,)).fetchall()
    db.close()
    return [dict(r) for r in rows]


def get_stats(client_id=None):
    db = get_db()
    where = "WHERE client_id = ?" if client_id else ""
    params = (client_id,) if client_id else ()

    total_posts = db.execute(f"SELECT COUNT(*) FROM posts {where}", params).fetchone()[0]
    total_replies = db.execute(f"SELECT COUNT(*) FROM replies {where}", params).fetchone()[0]
    total_likes = db.execute(f"SELECT COALESCE(SUM(likes), 0) FROM posts {where}", params).fetchone()[0]
    total_comments = db.execute(f"SELECT COALESCE(SUM(comments_count), 0) FROM posts {where}", params).fetchone()[0]
    total_shares = db.execute(f"SELECT COALESCE(SUM(shares), 0) FROM posts {where}", params).fetchone()[0]

    types = db.execute(f"SELECT content_type, COUNT(*) as count FROM posts {where} GROUP BY content_type", params).fetchall()

    db.close()
    return {
        "total_posts": total_posts,
        "total_replies": total_replies,
        "total_likes": total_likes,
        "total_comments": total_comments,
        "total_shares": total_shares,
        "by_type": {r["content_type"]: r["count"] for r in types}
    }


# Personality functions

def get_personalities():
    db = get_db()
    rows = db.execute("SELECT * FROM personalities ORDER BY name").fetchall()
    result = []
    for r in rows:
        p = dict(r)
        p["content_weights"] = json.loads(p.get("content_weights", "{}"))
        p["sample_phrases"] = json.loads(p.get("sample_phrases", "[]"))
        result.append(p)
    db.close()
    return result


def get_personality(personality_id):
    db = get_db()
    row = db.execute("SELECT * FROM personalities WHERE id = ?", (personality_id,)).fetchone()
    if not row:
        db.close()
        return None
    p = dict(row)
    p["content_weights"] = json.loads(p.get("content_weights", "{}"))
    p["sample_phrases"] = json.loads(p.get("sample_phrases", "[]"))
    db.close()
    return p


def suggest_personality(category, website=""):
    """Rule-based personality suggestion from category and website signals."""
    cat = (category or "").lower()
    web = (website or "").lower()
    combined = cat + " " + web

    # Keyword matching
    if any(w in combined for w in ["spa", "hot tub", "sauna", "wellness", "beauty", "salon", "massage"]):
        return 6  # Luxury & Aspirational
    if any(w in combined for w in ["band", "music", "artist", "dj", "producer", "singer", "guitar", "drums"]):
        return 5  # Creative & Quirky
    if any(w in combined for w in ["gym", "fitness", "personal trainer", "boxing", "crossfit", "pt "]):
        return 4  # Bold & Direct
    if any(w in combined for w in ["pub", "bar", "restaurant", "cafe", "food", "brewery", "venue", "club", "entertainment", "event"]):
        return 3  # Fun & Energetic
    if any(w in combined for w in ["web", "digital", "tech", "software", "agency", "marketing", "consulting", "accountant", "solicitor", "law", "financial", "insurance", "it ", "hosting"]):
        return 1  # Professional & Helpful
    if any(w in combined for w in ["plumb", "electric", "build", "roof", "garden", "clean", "handyman", "florist", "hairdresser", "beauty", "pet", "vet", "farm", "local"]):
        return 2  # Friendly & Casual

    # Default
    return 2  # Friendly & Casual


# Content pool functions

def get_content_pools(client_id=None, personality_id=None):
    db = get_db()
    if client_id:
        rows = db.execute("SELECT * FROM content_pools WHERE client_id = ? AND enabled = 1 ORDER BY created_at DESC", (client_id,)).fetchall()
    elif personality_id:
        rows = db.execute("SELECT * FROM content_pools WHERE personality_id = ? AND client_id IS NULL AND enabled = 1 ORDER BY created_at DESC", (personality_id,)).fetchall()
    else:
        rows = db.execute("SELECT * FROM content_pools WHERE enabled = 1 ORDER BY created_at DESC").fetchall()
    db.close()
    return [dict(r) for r in rows]


def add_content_pool(client_id=None, personality_id=None, name="", content_type="general", message="", hashtags="", link_comment=""):
    db = get_db()
    db.execute(
        "INSERT INTO content_pools (client_id, personality_id, name, content_type, message, hashtags, link_comment, enabled, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (client_id, personality_id, name, content_type, message, hashtags, link_comment, datetime.now().isoformat())
    )
    db.commit()
    pool_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    db.close()
    return pool_id


def delete_content_pool(pool_id):
    db = get_db()
    db.execute("DELETE FROM content_pools WHERE id = ?", (pool_id,))
    db.commit()
    db.close()


# Init on import
init_db()
