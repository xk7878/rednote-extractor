from __future__ import annotations

import bcrypt
from fastapi import Request, HTTPException
from fastapi.responses import RedirectResponse

from database import get_db


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_default_user():
    conn = get_db()
    exists = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if exists == 0:
        pw_hash = hash_password("admin123")
        conn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            ("admin", pw_hash),
        )
        conn.commit()
    conn.close()


def verify_login(username: str, password: str) -> bool:
    conn = get_db()
    row = conn.execute(
        "SELECT password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    conn.close()
    if not row:
        return False
    return verify_password(password, row["password_hash"])


def update_password(username: str, new_password: str):
    conn = get_db()
    pw_hash = hash_password(new_password)
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (pw_hash, username),
    )
    conn.commit()
    conn.close()


def get_session_user(request: Request) -> str | None:
    return request.session.get("user")


async def login_required(request: Request):
    user = get_session_user(request)
    if not user:
        if request.url.path.startswith("/api/"):
            raise HTTPException(status_code=401, detail="未登录")
        return RedirectResponse(url="/login", status_code=302)
    return user


async def api_login_required(request: Request):
    user = get_session_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="未登录")
    return user
