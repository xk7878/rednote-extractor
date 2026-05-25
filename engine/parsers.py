from __future__ import annotations

import re
import json
import time
from datetime import datetime, timezone, timedelta

# 北京时间时区
CST = timezone(timedelta(hours=8))


def parse_note_id_from_url(url: str) -> str:
    """从小红书各种URL格式中提取 note_id"""
    # /explore/{note_id} 或 /discovery/item/{note_id}
    m = re.search(r'/(?:explore|discovery/item)/([a-f0-9]{24})', url)
    if m:
        return m.group(1)

    # /search_result/{note_id} (老格式)
    m = re.search(r'/search_result/([a-f0-9]{24})', url)
    if m:
        return m.group(1)

    # 任意位置出现 24 位 hex
    m = re.search(r'([a-f0-9]{24})', url)
    if m:
        return m.group(1)

    raise ValueError(f"无法从链接中解析笔记ID: {url}")


def parse_api_response(api_json: dict) -> dict:
    """将 RED /api/sns/web/v1/feed 返回的 JSON 映射到输出字段"""
    try:
        items = api_json.get("data", {}).get("items", [])
        if not items:
            return _empty_result(error="API 返回数据为空")

        note_card = items[0].get("note_card", {})
        if not note_card:
            return _empty_result(error="无法解析笔记数据")

        user = note_card.get("user", {})
        interact = note_card.get("interact_info", {})
        tag_list = note_card.get("tag_list", [])
        impression = note_card.get("impression", {})

        # 话题提取 (type == "topic" 或 name 以 # 开头)
        topics = []
        for tag in tag_list:
            name = tag.get("name", "")
            if name:
                name = name.lstrip("#")
                topics.append(name)

        # 时间戳转换
        ts = note_card.get("time", 0)
        publish_time = ""
        if ts:
            try:
                # RED 返回的是毫秒时间戳
                if ts > 1e12:
                    ts = ts / 1000
                publish_time = datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d %H:%M:%S")
            except (ValueError, OSError):
                publish_time = str(ts)

        # 封面图
        cover_url = ""
        image_list = note_card.get("image_list", [])
        if image_list:
            cover_info = image_list[0].get("info_list", [])
            if cover_info:
                cover_url = cover_info[-1].get("url", "")
            if not cover_url:
                cover_url = image_list[0].get("url_default", "")
        if not cover_url:
            cover_url = note_card.get("cover", {}).get("url_default", "")

        note_type = note_card.get("type", "normal")

        return {
            "note_id": note_card.get("note_id", ""),
            "blogger_name": user.get("nickname", ""),
            "note_title": note_card.get("title", ""),
            "note_content": note_card.get("desc", ""),
            "video_transcript": "",
            "topics": topics,
            "publish_time": publish_time,
            "like_count": _parse_int(interact.get("liked_count", 0)),
            "favorite_count": _parse_int(interact.get("collected_count", 0)),
            "share_count": _parse_int(interact.get("share_count", 0)),
            "comment_count": _parse_int(interact.get("comment_count", 0)),
            "impression_count": _parse_int(impression.get("read_count", 0)),
            "note_type": note_type,
            "cover_url": cover_url,
            "raw_json": json.dumps(api_json, ensure_ascii=False),
            "extraction_method": "http",
            "success": True,
            "error_message": "",
            "retry_log": [],
        }
    except Exception as e:
        return _empty_result(error=f"解析异常: {str(e)}")


def parse_dom_initial_state(html: str) -> dict:
    """从页面 HTML 中提取 __INITIAL_STATE__ JSON"""
    # 尝试 __INITIAL_STATE__
    m = re.search(r'window\.__INITIAL_STATE__\s*=\s*({.*?});\s*</script>', html, re.DOTALL)
    if m:
        try:
            raw = m.group(1)
            # 处理可能的 undefined 值
            raw = raw.replace("undefined", "null")
            state = json.loads(raw)
            note_data = _extract_from_initial_state(state)
            if note_data:
                return note_data
        except (json.JSONDecodeError, KeyError):
            pass

    # 尝试 __NEXT_DATA__ (SSR)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(1))
            note_detail = (
                data.get("props", {})
                .get("pageProps", {})
                .get("noteDetail", {})
            )
            if note_detail:
                return _parse_note_detail(note_detail)
        except (json.JSONDecodeError, KeyError):
            pass

    return _empty_result(error="无法解析页面数据")


def _extract_from_initial_state(state: dict) -> dict | None:
    """从 __INITIAL_STATE__ 中提取笔记数据"""
    note = state.get("note", {}) or state.get("noteDetail", {})
    if not note:
        # 尝试更深层路径
        for key in ["noteDetailMap", "noteMap", "notes"]:
            mapping = state.get(key, {})
            if mapping:
                note = next(iter(mapping.values()), {})
                if note:
                    break
    if note:
        note_detail = note.get("noteDetail", note)
        return _parse_note_detail(note_detail)
    return None


def _parse_note_detail(note: dict) -> dict:
    """解析 noteDetail 对象 (来自 SSR 或 __INITIAL_STATE__)"""
    user = note.get("user", {})
    interact = note.get("interactInfo", {}) or note.get("interact_info", {})
    tag_list = note.get("tagList", []) or note.get("tag_list", [])
    impression = note.get("impression", {})
    image_list = note.get("imageList", []) or note.get("image_list", [])

    topics = []
    for tag in tag_list:
        name = tag.get("name", "")
        if name:
            topics.append(name.lstrip("#"))

    ts = note.get("time", 0)
    publish_time = ""
    if ts:
        try:
            if ts > 1e12:
                ts = ts / 1000
            publish_time = datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, OSError):
            publish_time = str(ts)

    cover_url = ""
    if image_list:
        cover_info = image_list[0].get("infoList", []) or image_list[0].get("info_list", [])
        if cover_info:
            cover_url = cover_info[-1].get("url", "")
        if not cover_url:
            cover_url = image_list[0].get("urlDefault", "") or image_list[0].get("url_default", "")

    note_type = note.get("type", "normal")

    return {
        "note_id": note.get("noteId", "") or note.get("note_id", ""),
        "blogger_name": user.get("nickname", ""),
        "note_title": note.get("title", ""),
        "note_content": note.get("desc", ""),
        "video_transcript": "",
        "topics": topics,
        "publish_time": publish_time,
        "like_count": _parse_int(interact.get("likedCount", interact.get("liked_count", 0))),
        "favorite_count": _parse_int(interact.get("collectedCount", interact.get("collected_count", 0))),
        "share_count": _parse_int(interact.get("shareCount", interact.get("share_count", 0))),
        "comment_count": _parse_int(interact.get("commentCount", interact.get("comment_count", 0))),
        "impression_count": _parse_int(impression.get("readCount", impression.get("read_count", 0))),
        "note_type": note_type,
        "cover_url": cover_url,
        "raw_json": json.dumps(note, ensure_ascii=False),
        "extraction_method": "playwright",
        "success": True,
        "error_message": "",
        "retry_log": [],
    }


def _parse_int(val) -> int:
    """安全转为整数"""
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        val = val.replace(",", "").replace("+", "").replace("万", "0000")
        try:
            return int(float(val))
        except ValueError:
            return 0
    return 0


def _empty_result(error: str = "") -> dict:
    return {
        "note_id": "",
        "blogger_name": "",
        "note_title": "",
        "note_content": "",
        "video_transcript": "",
        "topics": [],
        "publish_time": "",
        "like_count": 0,
        "favorite_count": 0,
        "share_count": 0,
        "comment_count": 0,
        "impression_count": 0,
        "note_type": "",
        "cover_url": "",
        "raw_json": "",
        "extraction_method": "",
        "success": False,
        "error_message": error,
        "retry_log": [],
    }
