import json

from fastapi import HTTPException, Request


async def bounded_json(request: Request, limit: int):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "Слишком большой запрос")
        data.extend(chunk)
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise HTTPException(422, "Ожидается корректный JSON в UTF-8") from None
