from __future__ import annotations

import os
import httpx

from engine.parsers import parse_note_id_from_url, _empty_result

API_BASE = "http://47.117.133.51:30015"


def get_proxy_from_env() -> str | None:
    """从环境变量获取代理地址，也支持显式配置"""
    for var in ("JUSTONE_PROXY", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    return None


class JustOneExtractor:
    """通过 Just One API 获取小红书笔记数据，无需 Cookie"""

    def __init__(self, token: str = "", proxy: str = ""):
        self._token = token
        self._proxy = proxy or get_proxy_from_env()

    def set_token(self, token: str):
        self._token = token

    def set_proxy(self, proxy: str):
        self._proxy = proxy

    async def extract(self, url: str) -> dict:
        try:
            note_id = parse_note_id_from_url(url)
        except ValueError:
            return await self._extract_by_share_link(url)

        if not self._token:
            return _empty_result(error="未配置 Just One API Token，请在设置页面配置")

        return await self._extract_by_note_id(note_id, url)

    async def _extract_by_note_id(self, note_id: str, url: str) -> dict:
        import asyncio
        loop = asyncio.get_event_loop()

        for version in ("v5", "v3", "v1"):
            try:
                result, data, message = await loop.run_in_executor(
                    None, lambda v=version: self._request(note_id, v)
                )
            except Exception as e:
                if version == "v1":
                    return _empty_result(error=f"API 调用异常: {str(e)}")
                continue

            if result and data:
                if isinstance(data, list):
                    if len(data) > 0:
                        return self._map_response(note_id, url, data[0])
                    continue
                elif isinstance(data, dict) and data:
                    return self._map_response(note_id, url, data)

            if version == "v1":
                return _empty_result(error=message or "API 返回空数据，请确认链接有效")

        return _empty_result(error="所有接口均失败")

    def _request(self, note_id: str, version: str) -> tuple[bool, any, str]:
        path = f"/api/xiaohongshu/get-note-detail/{version}"
        params = {"noteId": note_id, "token": self._token}
        try:
            resp = self._http_get(path, params)
            code = resp.get("code", -1)
            return code == 0, resp.get("data"), resp.get("message")
        except Exception:
            raise

    async def _extract_by_share_link(self, url: str) -> dict:
        if not self._token:
            return _empty_result(error="未配置 Just One API Token")

        import asyncio
        loop = asyncio.get_event_loop()
        try:
            result, data, message = await loop.run_in_executor(
                None, self._request_share, url
            )
        except Exception as e:
            return _empty_result(error=f"短链解析失败: {str(e)}")

        if result and data:
            note_id = data.get("note_id", "") if isinstance(data, dict) else data
            if note_id:
                return await self._extract_by_note_id(str(note_id), url)
        return _empty_result(error=message or "无法解析该链接")

    def _request_share(self, url: str) -> tuple[bool, any, str]:
        path = "/api/xiaohongshu/share-url-transfer/v1"
        params = {"shareUrl": url, "token": self._token}
        try:
            resp = self._http_get(path, params)
            code = resp.get("code", -1)
            return code == 0, resp.get("data"), resp.get("message")
        except Exception:
            raise

    def _http_get(self, path: str, params: dict) -> dict:
        with httpx.Client(
            proxy=self._proxy,
            timeout=60,
            follow_redirects=True,
        ) as client:
            resp = client.get(f"{API_BASE}{path}", params=params)
            resp.raise_for_status()
            return resp.json()

    def _map_response(self, note_id: str, url: str, data: dict) -> dict:
        note = data if isinstance(data, dict) else {}

        # v1 API: extract user from wrapper, then unwrap note from note_list
        user = note.get("user", {}) or note.get("author", {}) or note.get("note_user", {})
        if "note_list" in note and isinstance(note["note_list"], list) and len(note["note_list"]) > 0:
            note = note["note_list"][0]

        # v3/v7: user might be nested differently
        if not user:
            user = note.get("user", {}) or note.get("author", {}) or note.get("note_user", {})

        interact = note.get("interact_info", {}) or note.get("interactInfo", {})
        if not interact:
            interact = {
                "liked_count": note.get("liked_count") or note.get("likedCount", 0),
                "collected_count": note.get("collected_count") or note.get("collectedCount", 0),
                "share_count": note.get("share_count") or note.get("shareCount", 0),
                "comment_count": note.get("comment_count") or note.get("commentCount", 0),
            }

        topics = []
        # v3/v7: tag_list (list of dicts with "name")
        for tag in note.get("tag_list", []) or note.get("tagList", []):
            name = tag.get("name", "") if isinstance(tag, dict) else str(tag)
            if name:
                topics.append(name.lstrip("#"))
        # v1: topics (list of strings or dicts), hash_tag (list of dicts with "name")
        seen = set()
        for t in note.get("topics", []) or []:
            name = t.get("name", "") if isinstance(t, dict) else str(t)
            if name and name not in seen:
                seen.add(name)
                topics.append(name.lstrip("#"))
        for h in note.get("hash_tag", []) or note.get("hashTag", []) or []:
            name = h.get("name", "") if isinstance(h, dict) else str(h)
            if name:
                name = name.lstrip("#")
                if name and name not in seen:
                    seen.add(name)
                    topics.append(name)

        cover_url = ""
        # v3/v7: image_list, v1: images_list
        images = note.get("image_list") or note.get("imageList") or note.get("images_list") or note.get("imagesList") or []
        if images and isinstance(images, list) and len(images) > 0:
            img = images[0]
            if isinstance(img, dict):
                info_list = img.get("info_list", []) or img.get("infoList", [])
                cover_url = info_list[-1].get("url", "") if info_list else (img.get("url_default") or img.get("url", ""))
            elif isinstance(img, str):
                cover_url = img

        ts = note.get("time") or note.get("create_time") or note.get("publish_time") or note.get("timestamp") or 0
        publish_time = ""
        if ts:
            try:
                from datetime import datetime, timezone, timedelta
                if float(ts) > 1e12:
                    ts = float(ts) / 1000
                publish_time = datetime.fromtimestamp(float(ts), tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                publish_time = str(ts)

        import json
        return {
            "note_id": note.get("note_id") or note.get("noteId") or note.get("id", note_id),
            "blogger_name": user.get("nickname") or user.get("nick_name", "") or note.get("nickname", ""),
            "note_title": note.get("title", "") or note.get("display_title", ""),
            "note_content": note.get("desc", "") or note.get("content", ""),
            "video_transcript": note.get("video_transcript", ""),
            "topics": topics,
            "publish_time": publish_time,
            "like_count": self._int(interact.get("liked_count") or interact.get("likedCount", 0)),
            "favorite_count": self._int(interact.get("collected_count") or interact.get("collectedCount", 0)),
            "share_count": self._int(interact.get("share_count") or interact.get("shareCount", 0)),
            "comment_count": self._int(interact.get("comment_count") or interact.get("commentCount", 0)),
            "impression_count": self._int(note.get("view_count") or note.get("read_count", 0)),
            "note_type": note.get("type") or note.get("note_type", "normal"),
            "cover_url": cover_url,
            "raw_json": json.dumps(note, ensure_ascii=False),
            "extraction_method": "justone_api",
            "success": True,
            "error_message": "",
            "retry_log": [],
        }

    @staticmethod
    def _int(val) -> int:
        if isinstance(val, int):
            return val
        if isinstance(val, str):
            val = val.replace(",", "").replace("+", "").replace("万", "0000")
            try:
                return int(float(val))
            except ValueError:
                return 0
        return 0
