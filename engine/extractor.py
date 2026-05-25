from engine.parsers import parse_note_id_from_url, _empty_result
from engine.justone_extractor import JustOneExtractor


class RedNoteExtractor:
    """提取编排器：使用 Just One API"""

    def __init__(self):
        self._api = JustOneExtractor()

    def set_token(self, token: str):
        self._api.set_token(token)

    def set_proxy(self, proxy: str):
        self._api.set_proxy(proxy)

    async def extract(self, url: str, **kwargs) -> dict:
        try:
            parse_note_id_from_url(url)
        except ValueError as e:
            return _empty_result(error=str(e))

        return await self._api.extract(url)

    async def close(self):
        pass
