from __future__ import annotations

import sqlite3
import json
import os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rednote_extractor.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            username        TEXT NOT NULL UNIQUE,
            password_hash   TEXT NOT NULL,
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS api_config (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            api_token       TEXT NOT NULL DEFAULT '',
            deepseek_key    TEXT NOT NULL DEFAULT '',
            proxy_url       TEXT DEFAULT '',
            is_active       INTEGER DEFAULT 1,
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS notes (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            note_id         TEXT NOT NULL UNIQUE,
            note_url        TEXT NOT NULL DEFAULT '',
            blogger_name    TEXT DEFAULT '',
            note_title      TEXT DEFAULT '',
            note_content    TEXT DEFAULT '',
            video_transcript TEXT DEFAULT '',
            topics          TEXT DEFAULT '[]',
            publish_time    TEXT DEFAULT '',
            like_count      INTEGER DEFAULT 0,
            favorite_count  INTEGER DEFAULT 0,
            share_count     INTEGER DEFAULT 0,
            comment_count   INTEGER DEFAULT 0,
            impression_count INTEGER DEFAULT 0,
            note_type       TEXT DEFAULT '',
            cover_url       TEXT DEFAULT '',
            last_extraction_method TEXT DEFAULT '',
            last_extracted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS extraction_snapshots (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            note_id         TEXT NOT NULL,
            like_count      INTEGER DEFAULT 0,
            favorite_count  INTEGER DEFAULT 0,
            share_count     INTEGER DEFAULT 0,
            comment_count   INTEGER DEFAULT 0,
            impression_count INTEGER DEFAULT 0,
            raw_json        TEXT DEFAULT '',
            extraction_method TEXT DEFAULT '',
            success         INTEGER DEFAULT 0,
            error_message   TEXT DEFAULT '',
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (note_id) REFERENCES notes(note_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS ai_generations (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            note_id         TEXT NOT NULL,
            generation_type TEXT NOT NULL DEFAULT 'optimize',
            source_title    TEXT DEFAULT '',
            source_content  TEXT DEFAULT '',
            note_topics     TEXT DEFAULT '[]',
            ai_keywords     TEXT DEFAULT '[]',
            user_keywords   TEXT DEFAULT '[]',
            generated_title TEXT DEFAULT '',
            generated_content TEXT DEFAULT '',
            script_analysis TEXT DEFAULT '',
            model           TEXT DEFAULT 'deepseek-v4-pro',
            created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (note_id) REFERENCES notes(note_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_snapshots_note_id ON extraction_snapshots(note_id);
        CREATE INDEX IF NOT EXISTS idx_generations_note_id ON ai_generations(note_id);
    """)
    _migrate(conn)
    conn.commit()
    conn.close()


def _migrate(conn):
    """兼容旧版本数据库"""
    cols = [row[1] for row in conn.execute("PRAGMA table_info(api_config)").fetchall()]

    if "proxy_url" not in cols:
        conn.execute("ALTER TABLE api_config ADD COLUMN proxy_url TEXT DEFAULT ''")
    if "deepseek_key" not in cols:
        conn.execute("ALTER TABLE api_config ADD COLUMN deepseek_key TEXT DEFAULT ''")

    # 迁移旧 extraction_history → notes + extraction_snapshots
    has_old = True
    try:
        conn.execute("SELECT * FROM extraction_history LIMIT 0")
    except Exception:
        has_old = False

    if has_old:
        old_rows = conn.execute(
            "SELECT * FROM extraction_history ORDER BY id ASC"
        ).fetchall()
        for row in old_rows:
            r = dict(row)
            note_id_val = r.get("note_id", "")
            if not note_id_val:
                continue
            # 写入 notes (INSERT OR IGNORE 防止重复)
            conn.execute("""
                INSERT OR IGNORE INTO notes
                    (note_id, note_url, blogger_name, note_title, note_content,
                     video_transcript, topics, publish_time, like_count, favorite_count,
                     share_count, comment_count, impression_count, note_type, cover_url,
                     last_extraction_method, last_extracted_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                note_id_val,
                r.get("note_url", ""),
                r.get("blogger_name", ""),
                r.get("note_title", ""),
                r.get("note_content", ""),
                r.get("video_transcript", ""),
                r.get("topics", "[]"),
                r.get("publish_time", ""),
                r.get("like_count", 0),
                r.get("favorite_count", 0),
                r.get("share_count", 0),
                r.get("comment_count", 0),
                r.get("impression_count", 0),
                r.get("note_type", ""),
                r.get("cover_url", ""),
                r.get("extraction_method", ""),
                r.get("created_at", ""),
                r.get("created_at", ""),
            ))
            # 写入快照
            conn.execute("""
                INSERT INTO extraction_snapshots
                    (note_id, like_count, favorite_count, share_count,
                     comment_count, impression_count, raw_json,
                     extraction_method, success, error_message, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                note_id_val,
                r.get("like_count", 0),
                r.get("favorite_count", 0),
                r.get("share_count", 0),
                r.get("comment_count", 0),
                r.get("impression_count", 0),
                r.get("raw_json", ""),
                r.get("extraction_method", ""),
                r.get("success", 0),
                r.get("error_message", ""),
                r.get("created_at", ""),
            ))
        try:
            conn.execute("DROP TABLE extraction_history")
        except Exception:
            pass
        conn.commit()


# --- users ---

def get_user_count() -> int:
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    conn.close()
    return count


def get_user_by_username(username: str) -> dict | None:
    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_user_password(username: str, password_hash: str):
    conn = get_db()
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (password_hash, username),
    )
    conn.commit()
    conn.close()


# --- notes ---

def upsert_note(data: dict):
    """插入或更新笔记主记录"""
    conn = get_db()
    note_id_val = data.get("note_id", "")
    existing = conn.execute(
        "SELECT id FROM notes WHERE note_id = ?", (note_id_val,)
    ).fetchone()

    now = __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if existing:
        conn.execute("""
            UPDATE notes SET
                note_url = ?, blogger_name = ?, note_title = ?,
                note_content = ?, video_transcript = ?, topics = ?,
                publish_time = ?, like_count = ?, favorite_count = ?,
                share_count = ?, comment_count = ?, impression_count = ?,
                note_type = ?, cover_url = ?,
                last_extraction_method = ?, last_extracted_at = ?
            WHERE note_id = ?
        """, (
            data.get("note_url", ""),
            data.get("blogger_name", ""),
            data.get("note_title", ""),
            data.get("note_content", ""),
            data.get("video_transcript", ""),
            json.dumps(data.get("topics", []), ensure_ascii=False),
            data.get("publish_time", ""),
            data.get("like_count", 0),
            data.get("favorite_count", 0),
            data.get("share_count", 0),
            data.get("comment_count", 0),
            data.get("impression_count", 0),
            data.get("note_type", ""),
            data.get("cover_url", ""),
            data.get("extraction_method", ""),
            now,
            note_id_val,
        ))
    else:
        conn.execute("""
            INSERT INTO notes
                (note_id, note_url, blogger_name, note_title, note_content,
                 video_transcript, topics, publish_time, like_count, favorite_count,
                 share_count, comment_count, impression_count, note_type, cover_url,
                 last_extraction_method, last_extracted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            note_id_val,
            data.get("note_url", ""),
            data.get("blogger_name", ""),
            data.get("note_title", ""),
            data.get("note_content", ""),
            data.get("video_transcript", ""),
            json.dumps(data.get("topics", []), ensure_ascii=False),
            data.get("publish_time", ""),
            data.get("like_count", 0),
            data.get("favorite_count", 0),
            data.get("share_count", 0),
            data.get("comment_count", 0),
            data.get("impression_count", 0),
            data.get("note_type", ""),
            data.get("cover_url", ""),
            data.get("extraction_method", ""),
            now,
        ))
    conn.commit()
    conn.close()


def get_notes(page: int = 1, per_page: int = 20):
    conn = get_db()
    offset = (page - 1) * per_page
    total = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM notes ORDER BY last_extracted_at DESC LIMIT ? OFFSET ?",
        (per_page, offset),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows], total


def get_note_by_note_id(note_id: str) -> dict | None:
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM notes WHERE note_id = ?", (note_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def delete_note(note_id: str):
    conn = get_db()
    conn.execute("DELETE FROM extraction_snapshots WHERE note_id = ?", (note_id,))
    conn.execute("DELETE FROM ai_generations WHERE note_id = ?", (note_id,))
    conn.execute("DELETE FROM notes WHERE note_id = ?", (note_id,))
    conn.commit()
    conn.close()


# --- extraction_snapshots ---

def add_snapshot(data: dict) -> int:
    conn = get_db()
    cur = conn.execute("""
        INSERT INTO extraction_snapshots
            (note_id, like_count, favorite_count, share_count, comment_count,
             impression_count, raw_json, extraction_method, success, error_message)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        data.get("note_id", ""),
        data.get("like_count", 0),
        data.get("favorite_count", 0),
        data.get("share_count", 0),
        data.get("comment_count", 0),
        data.get("impression_count", 0),
        data.get("raw_json", ""),
        data.get("extraction_method", ""),
        1 if data.get("success") else 0,
        data.get("error_message", ""),
    ))
    conn.commit()
    row_id = cur.lastrowid
    conn.close()
    return row_id


def get_snapshots(note_id: str, limit: int = 50) -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM extraction_snapshots WHERE note_id = ? ORDER BY id DESC LIMIT ?",
        (note_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# --- ai_generations ---

def save_generation(data: dict) -> int:
    conn = get_db()
    cur = conn.execute("""
        INSERT INTO ai_generations
            (note_id, generation_type, source_title, source_content,
             note_topics, ai_keywords, user_keywords,
             generated_title, generated_content, script_analysis, model)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        data.get("note_id", ""),
        data.get("generation_type", "optimize"),
        data.get("source_title", ""),
        data.get("source_content", ""),
        json.dumps(data.get("note_topics", []), ensure_ascii=False),
        json.dumps(data.get("ai_keywords", []), ensure_ascii=False),
        json.dumps(data.get("user_keywords", []), ensure_ascii=False),
        data.get("generated_title", ""),
        data.get("generated_content", ""),
        data.get("script_analysis", ""),
        data.get("model", "deepseek-v4-pro"),
    ))
    conn.commit()
    row_id = cur.lastrowid
    conn.close()
    return row_id


def get_generations(note_id: str, gen_type: str = "") -> list[dict]:
    conn = get_db()
    if gen_type:
        rows = conn.execute(
            "SELECT * FROM ai_generations WHERE note_id = ? AND generation_type = ? ORDER BY id DESC",
            (note_id, gen_type),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM ai_generations WHERE note_id = ? ORDER BY id DESC",
            (note_id,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_generation(generation_id: int) -> dict | None:
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM ai_generations WHERE id = ?", (generation_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


# --- api_config ---

def get_api_token() -> str:
    conn = get_db()
    row = conn.execute(
        "SELECT api_token FROM api_config WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    return row["api_token"] if row else ""


def get_proxy_url() -> str:
    conn = get_db()
    row = conn.execute(
        "SELECT proxy_url FROM api_config WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    return row["proxy_url"] if row else ""


def get_deepseek_key() -> str:
    conn = get_db()
    row = conn.execute(
        "SELECT deepseek_key FROM api_config WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    return row["deepseek_key"] if row else ""


def save_api_token(token: str):
    _upsert_config("api_token", token)


def save_proxy_url(proxy_url: str):
    _upsert_config("proxy_url", proxy_url)


def save_deepseek_key(key: str):
    _upsert_config("deepseek_key", key)


def _upsert_config(field: str, value: str):
    conn = get_db()
    row = conn.execute("SELECT id FROM api_config WHERE is_active = 1").fetchone()
    now = __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if row:
        conn.execute(
            f"UPDATE api_config SET {field} = ?, updated_at = ? WHERE id = ?",
            (value, now, row["id"]),
        )
    else:
        conn.execute(
            f"INSERT INTO api_config ({field}) VALUES (?)", (value,)
        )
    conn.commit()
    conn.close()


def get_all_config() -> dict:
    conn = get_db()
    row = conn.execute(
        "SELECT api_token, deepseek_key, proxy_url FROM api_config WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    if not row:
        return {"api_token": "", "deepseek_key": "", "proxy_url": ""}
    return {
        "api_token": row["api_token"],
        "deepseek_key": row["deepseek_key"],
        "proxy_url": row["proxy_url"],
    }
