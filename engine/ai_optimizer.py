from __future__ import annotations

import json
import httpx


class AIOptimizer:
    """DeepSeek API 调用：内容优化 + 脚本分析 + 关键词生成"""

    BASE_URL = "https://api.deepseek.com/v1"

    async def _chat(self, system: str, user: str, api_key: str) -> str:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.8,
            "max_tokens": 2048,
        }
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                f"{self.BASE_URL}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    async def generate_keywords(self, title: str, content: str, api_key: str) -> list[str]:
        system = "你是小红书运营专家，非常了解平台热门话题和搜索趋势。"
        user = f"""根据以下笔记内容，推荐10个小红书平台当前热门且相关的关键词/话题标签。

标题：{title}
内容：{content[:500]}

要求：关键词要热门、有搜索量、与内容相关。只返回JSON字符串数组，如 ["关键词1", "关键词2"]"""
        resp = await self._chat(system, user, api_key)
        return self._parse_list(resp)

    async def optimize(
        self,
        title: str,
        content: str,
        note_topics: list,
        ai_keywords: list,
        user_keywords: list,
        api_key: str,
    ) -> dict:
        all_keywords = list(dict.fromkeys(note_topics + ai_keywords + user_keywords))
        kw_str = "、".join(all_keywords) if all_keywords else "无指定"

        system = "你是小红书内容优化专家，擅长写出爆款标题和优质内容。"
        user = f"""根据以下信息，优化标题和内容：

原标题：{title}
原内容：{content[:800]}
热门关键词：{kw_str}

要求：
1. 生成1条吸引眼球的标题（含emoji，20字以内）
2. 生成1条优质内容（自然融入关键词，带上话题标签，200-500字）
3. 风格符合小红书社区调性，亲切自然
4. 内容中必须自然融入上述关键词，不要堆砌

只返回 JSON 格式，不要其他内容：
{{"title": "...", "content": "..."}}"""
        resp = await self._chat(system, user, api_key)
        return self._parse_json(resp, ["title", "content"])

    async def analyze_script(
        self,
        title: str,
        content: str,
        video_transcript: str,
        api_key: str,
    ) -> dict:
        transcript_info = f"\n视频口播稿：{video_transcript[:1000]}" if video_transcript else ""
        system = "你是小红书爆款内容分析师，擅长拆解笔记的脚本结构和传播逻辑。"
        user = f"""请分析以下小红书笔记，拆解其脚本/口播稿结构：

标题：{title}
内容：{content[:1000]}{transcript_info}

请分析并输出以下7个维度，只返回 JSON 格式：

{{
  "hook": "开场钩子分析（前3秒如何抓住注意力）",
  "pain_point": "痛点/场景导入分析",
  "structure": ["内容主体结构点1", "点2", "点3"],
  "climax": "转折/高潮分析",
  "ending": "结尾引导分析（互动话术、关注引导）",
  "rhythm_analysis": "整体节奏分析（时长分配、情绪曲线）",
  "viral_formula": "可复用的爆款公式总结"
}}

不要返回 JSON 之外的任何内容。"""
        resp = await self._chat(system, user, api_key)
        return self._parse_json(resp, ["hook", "pain_point", "structure", "climax", "ending", "rhythm_analysis", "viral_formula"])

    @staticmethod
    def _parse_json(raw: str, required_keys: list) -> dict:
        raw = raw.strip()
        if raw.startswith("```"):
            lines = raw.split("\n")
            lines = [l for l in lines if not l.startswith("```")]
            raw = "\n".join(lines)
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            # Try to extract JSON from markdown
            import re
            match = re.search(r'\{.*\}', raw, re.DOTALL)
            if match:
                try:
                    result = json.loads(match.group())
                except json.JSONDecodeError:
                    return {"raw": raw, "error": "JSON 解析失败"}
            else:
                return {"raw": raw, "error": "JSON 解析失败"}
        return {k: result.get(k, "") for k in required_keys}

    @staticmethod
    def _parse_list(raw: str) -> list[str]:
        raw = raw.strip()
        if raw.startswith("```"):
            lines = raw.split("\n")
            lines = [l for l in lines if not l.startswith("```")]
            raw = "\n".join(lines)
        try:
            result = json.loads(raw)
            if isinstance(result, list):
                return result[:10]
        except json.JSONDecodeError:
            import re
            match = re.search(r'\[.*\]', raw, re.DOTALL)
            if match:
                try:
                    result = json.loads(match.group())
                    if isinstance(result, list):
                        return result[:10]
                except json.JSONDecodeError:
                    pass
        return []
