from __future__ import annotations

import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from database import (
    init_db, get_notes, get_note_by_note_id, delete_note,
    upsert_note, add_snapshot, get_snapshots,
    save_generation, get_generations, get_generation,
    get_api_token, save_api_token,
    get_proxy_url, save_proxy_url,
    get_deepseek_key, save_deepseek_key,
    get_all_config,
)
from models import (
    ExtractionRequest, TokenInput, ProxyInput, DeepSeekKeyInput,
    LoginInput, PasswordInput, OptimizeRequest, ScriptAnalysisRequest,
)
from auth import (
    create_default_user, verify_login, update_password,
    get_session_user, api_login_required,
)
from engine.extractor import RedNoteExtractor
from engine.ai_optimizer import AIOptimizer

SECRET_KEY = "rednote-extractor-secret-key-2026"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    create_default_user()
    token = get_api_token()
    proxy = get_proxy_url()
    if token:
        extractor.set_token(token)
    if proxy:
        extractor.set_proxy(proxy)
    yield
    await extractor.close()


app = FastAPI(title="小红书笔记分析工具", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
extractor = RedNoteExtractor()
ai_optimizer = AIOptimizer()


# --- Auth routes ---

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if get_session_user(request):
        return RedirectResponse(url="/")
    return templates.TemplateResponse(request, "login.html")


@app.post("/api/login")
async def api_login(request: Request, body: LoginInput):
    if verify_login(body.username, body.password):
        request.session["user"] = body.username
        return JSONResponse(content={"ok": True, "message": "登录成功"})
    return JSONResponse(content={"ok": False, "message": "用户名或密码错误"})


@app.post("/api/logout")
async def api_logout(request: Request):
    request.session.clear()
    return JSONResponse(content={"ok": True, "message": "已登出"})


@app.put("/api/account")
async def api_update_password(request: Request, body: PasswordInput):
    if not verify_login(body.username, body.old_password):
        return JSONResponse(content={"ok": False, "message": "原密码错误"})
    update_password(body.username, body.new_password)
    request.session.clear()
    return JSONResponse(content={"ok": True, "message": "密码已修改，请重新登录"})


# --- Page routes (require login) ---

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    if not get_session_user(request):
        return RedirectResponse(url="/login")
    config = get_all_config()
    return templates.TemplateResponse(request, "index.html", {
        "has_token": bool(config["api_token"]),
        "has_deepseek": bool(config["deepseek_key"]),
    })


@app.get("/history", response_class=HTMLResponse)
async def history_page(request: Request):
    if not get_session_user(request):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse(request, "history.html")


@app.get("/detail/{note_id}", response_class=HTMLResponse)
async def detail_page(request: Request, note_id: str):
    if not get_session_user(request):
        return RedirectResponse(url="/login")
    note = get_note_by_note_id(note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    note["topics"] = json.loads(note["topics"]) if isinstance(note["topics"], str) else note["topics"]
    snapshots = get_snapshots(note_id)
    generations = get_generations(note_id)
    for g in generations:
        for field in ("note_topics", "ai_keywords", "user_keywords"):
            g[field] = json.loads(g[field]) if isinstance(g.get(field), str) else g.get(field, [])
        if g.get("script_analysis") and isinstance(g["script_analysis"], str):
            try:
                g["script_analysis"] = json.loads(g["script_analysis"])
            except Exception:
                pass
    config = get_all_config()
    return templates.TemplateResponse(request, "detail.html", {
        "note": note,
        "snapshots": snapshots,
        "generations": generations,
        "has_deepseek": bool(config["deepseek_key"]),
    })


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    if not get_session_user(request):
        return RedirectResponse(url="/login")
    config = get_all_config()
    user = get_session_user(request)
    return templates.TemplateResponse(request, "settings.html", {
        "token": config["api_token"],
        "proxy": config["proxy_url"],
        "has_token": bool(config["api_token"]),
        "has_deepseek": bool(config["deepseek_key"]),
        "current_user": user,
    })


# --- API routes (require login) ---

@app.post("/api/extract")
async def api_extract(request: Request, body: ExtractionRequest):
    await api_login_required(request)
    try:
        result = await extractor.extract(body.url)
        note_id = result.get("note_id", "")
        if not note_id:
            return JSONResponse(content={"ok": False, "message": "无法解析笔记ID", "data": None})

        # 写入/更新主记录
        upsert_note({
            "note_id": note_id,
            "note_url": body.url,
            "blogger_name": result.get("blogger_name", ""),
            "note_title": result.get("note_title", ""),
            "note_content": result.get("note_content", ""),
            "video_transcript": result.get("video_transcript", ""),
            "topics": result.get("topics", []),
            "publish_time": result.get("publish_time", ""),
            "like_count": result.get("like_count", 0),
            "favorite_count": result.get("favorite_count", 0),
            "share_count": result.get("share_count", 0),
            "comment_count": result.get("comment_count", 0),
            "impression_count": result.get("impression_count", 0),
            "note_type": result.get("note_type", ""),
            "cover_url": result.get("cover_url", ""),
            "extraction_method": result.get("extraction_method", ""),
        })

        # 追加历史快照
        add_snapshot({
            "note_id": note_id,
            "like_count": result.get("like_count", 0),
            "favorite_count": result.get("favorite_count", 0),
            "share_count": result.get("share_count", 0),
            "comment_count": result.get("comment_count", 0),
            "impression_count": result.get("impression_count", 0),
            "raw_json": result.get("raw_json", ""),
            "extraction_method": result.get("extraction_method", ""),
            "success": result.get("success", False),
            "error_message": result.get("error_message", ""),
        })

        result["note_id"] = note_id
        return JSONResponse(content={
            "ok": result.get("success", False),
            "message": "提取成功" if result.get("success") else result.get("error_message", "提取失败"),
            "data": result,
        })
    except ValueError as e:
        return JSONResponse(content={"ok": False, "message": str(e), "data": None})
    except Exception as e:
        return JSONResponse(content={"ok": False, "message": f"提取异常: {str(e)}", "data": None})


@app.post("/api/retry/{note_id}")
async def api_retry_extraction(request: Request, note_id: str):
    await api_login_required(request)
    note = get_note_by_note_id(note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    try:
        result = await extractor.extract(note["note_url"])
        upsert_note({
            "note_id": note_id,
            "note_url": note["note_url"],
            "blogger_name": result.get("blogger_name", ""),
            "note_title": result.get("note_title", ""),
            "note_content": result.get("note_content", ""),
            "video_transcript": result.get("video_transcript", ""),
            "topics": result.get("topics", []),
            "publish_time": result.get("publish_time", ""),
            "like_count": result.get("like_count", 0),
            "favorite_count": result.get("favorite_count", 0),
            "share_count": result.get("share_count", 0),
            "comment_count": result.get("comment_count", 0),
            "impression_count": result.get("impression_count", 0),
            "note_type": result.get("note_type", ""),
            "cover_url": result.get("cover_url", ""),
            "extraction_method": result.get("extraction_method", ""),
        })
        add_snapshot({
            "note_id": note_id,
            "like_count": result.get("like_count", 0),
            "favorite_count": result.get("favorite_count", 0),
            "share_count": result.get("share_count", 0),
            "comment_count": result.get("comment_count", 0),
            "impression_count": result.get("impression_count", 0),
            "raw_json": result.get("raw_json", ""),
            "extraction_method": result.get("extraction_method", ""),
            "success": result.get("success", False),
            "error_message": result.get("error_message", ""),
        })
        return JSONResponse(content={
            "ok": result.get("success", False),
            "message": "更新成功" if result.get("success") else result.get("error_message", "更新失败"),
            "data": result,
        })
    except Exception as e:
        return JSONResponse(content={"ok": False, "message": f"更新异常: {str(e)}", "data": None})


@app.get("/api/notes")
async def api_notes(request: Request, page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100)):
    await api_login_required(request)
    records, total = get_notes(page, per_page)
    for r in records:
        r["topics"] = json.loads(r["topics"]) if isinstance(r["topics"], str) else r["topics"]
    return JSONResponse(content={"ok": True, "data": records, "total": total, "page": page, "per_page": per_page})


@app.get("/api/notes/{note_id}")
async def api_get_note(request: Request, note_id: str):
    await api_login_required(request)
    note = get_note_by_note_id(note_id)
    if not note:
        raise HTTPException(status_code=404, detail="笔记不存在")
    note["topics"] = json.loads(note["topics"]) if isinstance(note["topics"], str) else note["topics"]
    snapshots = get_snapshots(note_id)
    return JSONResponse(content={"ok": True, "data": note, "snapshots": snapshots})


@app.delete("/api/notes/{note_id}")
async def api_delete_note(request: Request, note_id: str):
    await api_login_required(request)
    delete_note(note_id)
    return JSONResponse(content={"ok": True, "message": "已删除"})


@app.get("/api/notes/{note_id}/snapshots")
async def api_snapshots(request: Request, note_id: str):
    await api_login_required(request)
    snapshots = get_snapshots(note_id)
    return JSONResponse(content={"ok": True, "data": snapshots})


# --- AI routes ---

@app.post("/api/optimize")
async def api_optimize(request: Request, body: OptimizeRequest):
    await api_login_required(request)
    deepseek_key = get_deepseek_key()
    if not deepseek_key:
        return JSONResponse(content={"ok": False, "message": "请先在设置页配置 DeepSeek API Key"})

    try:
        result = await ai_optimizer.optimize(
            title=body.source_title,
            content=body.source_content,
            note_topics=body.note_topics,
            ai_keywords=body.ai_keywords,
            user_keywords=body.user_keywords,
            api_key=deepseek_key,
        )
        gen_id = save_generation({
            "note_id": body.note_id,
            "generation_type": "optimize",
            "source_title": body.source_title,
            "source_content": body.source_content,
            "note_topics": body.note_topics,
            "ai_keywords": body.ai_keywords,
            "user_keywords": body.user_keywords,
            "generated_title": result.get("title", ""),
            "generated_content": result.get("content", ""),
            "model": "deepseek-v4-pro",
        })
        return JSONResponse(content={
            "ok": True,
            "data": {"id": gen_id, **result},
        })
    except Exception as e:
        return JSONResponse(content={"ok": False, "message": f"AI 优化失败: {str(e)}"})


@app.post("/api/analyze-script")
async def api_analyze_script(request: Request, body: ScriptAnalysisRequest):
    await api_login_required(request)
    deepseek_key = get_deepseek_key()
    if not deepseek_key:
        return JSONResponse(content={"ok": False, "message": "请先在设置页配置 DeepSeek API Key"})

    try:
        result = await ai_optimizer.analyze_script(
            title=body.title,
            content=body.content,
            video_transcript=body.video_transcript,
            api_key=deepseek_key,
        )
        gen_id = save_generation({
            "note_id": body.note_id,
            "generation_type": "script_analysis",
            "source_title": body.title,
            "source_content": body.content,
            "script_analysis": json.dumps(result, ensure_ascii=False),
            "model": "deepseek-v4-pro",
        })
        return JSONResponse(content={
            "ok": True,
            "data": {"id": gen_id, **result},
        })
    except Exception as e:
        return JSONResponse(content={"ok": False, "message": f"脚本分析失败: {str(e)}"})


@app.get("/api/notes/{note_id}/generations")
async def api_generations(request: Request, note_id: str, gen_type: str = Query("")):
    await api_login_required(request)
    generations = get_generations(note_id, gen_type)
    for g in generations:
        for field in ("note_topics", "ai_keywords", "user_keywords"):
            g[field] = json.loads(g[field]) if isinstance(g.get(field), str) else g.get(field, [])
        if g.get("script_analysis") and isinstance(g["script_analysis"], str):
            try:
                g["script_analysis"] = json.loads(g["script_analysis"])
            except Exception:
                pass
    return JSONResponse(content={"ok": True, "data": generations})


# --- AI keywords generation ---

@app.post("/api/generate-keywords")
async def api_generate_keywords(request: Request):
    await api_login_required(request)
    deepseek_key = get_deepseek_key()
    if not deepseek_key:
        return JSONResponse(content={"ok": False, "message": "请先配置 DeepSeek API Key"})

    body = await request.json()
    title = body.get("title", "")
    content = body.get("content", "")

    try:
        keywords = await ai_optimizer.generate_keywords(title, content, deepseek_key)
        return JSONResponse(content={"ok": True, "data": keywords})
    except Exception as e:
        return JSONResponse(content={"ok": False, "message": f"关键词生成失败: {str(e)}"})


# --- Config routes ---

@app.post("/api/token")
async def api_save_token(request: Request, body: TokenInput):
    await api_login_required(request)
    save_api_token(body.token)
    extractor.set_token(body.token)
    return JSONResponse(content={"ok": True, "message": "Token 已保存"})


@app.post("/api/deepseek-key")
async def api_save_deepseek_key(request: Request, body: DeepSeekKeyInput):
    await api_login_required(request)
    save_deepseek_key(body.key)
    return JSONResponse(content={"ok": True, "message": "DeepSeek Key 已保存"})


@app.post("/api/proxy")
async def api_save_proxy(request: Request, body: ProxyInput):
    await api_login_required(request)
    save_proxy_url(body.proxy_url)
    extractor.set_proxy(body.proxy_url)
    return JSONResponse(content={"ok": True, "message": "代理已保存"})


@app.get("/api/config")
async def api_get_config(request: Request):
    await api_login_required(request)
    config = get_all_config()
    config["has_token"] = bool(config["api_token"])
    config["has_deepseek"] = bool(config["deepseek_key"])
    config["has_proxy"] = bool(config["proxy_url"])
    return JSONResponse(content={"ok": True, "data": config})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
