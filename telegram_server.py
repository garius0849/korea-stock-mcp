"""텔레그램 전용 MCP 서버 (Render 배포용)

환경변수
  TELEGRAM_BOT_TOKEN  BotFather에서 받은 봇 토큰 (필수)
  TELEGRAM_CHAT_ID    메시지를 받을 내 채팅 ID (선택: 없으면 봇에게 최근 보낸 메시지에서 자동으로 찾음)
"""
import os

import httpx
from mcp.server.fastmcp import FastMCP

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

mcp = FastMCP("telegram", host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))


async def _api(method: str, **params) -> dict:
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN 환경변수가 없습니다.")
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=params)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"텔레그램 오류: {data.get('description')}")
    return data


async def _chat_id() -> str:
    if CHAT_ID:
        return CHAT_ID
    updates = (await _api("getUpdates", limit=50)).get("result", [])
    for u in reversed(updates):
        msg = u.get("message") or u.get("edited_message")
        if msg:
            return str(msg["chat"]["id"])
    raise RuntimeError("받는 사람을 찾지 못했습니다. 텔레그램에서 봇에게 아무 메시지나 보낸 뒤 다시 시도하세요.")


@mcp.tool()
async def send_telegram(text: str) -> str:
    """사용자 본인의 텔레그램으로 메시지를 보낸다. 긴 글은 4,000자씩 나눠 보낸다.
    요약·알림·리포트 결과 등을 폰으로 받아보고 싶을 때 사용."""
    chat = await _chat_id()
    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)] or [""]
    for c in chunks:
        await _api("sendMessage", chat_id=chat, text=c, disable_web_page_preview=True)
    return f"보냈습니다 ({len(chunks)}개 메시지)."


@mcp.tool()
async def read_telegram(limit: int = 10) -> list[dict]:
    """봇이 받은 최근 메시지를 읽는다(최근 24시간 이내). 텔레그램으로 남긴 메모·할 일을 가져올 때 사용."""
    updates = (await _api("getUpdates", limit=100)).get("result", [])
    out = []
    for u in updates:
        msg = u.get("message") or u.get("edited_message")
        if msg and msg.get("text"):
            out.append({"보낸사람": msg["from"].get("first_name"), "내용": msg["text"], "시각": msg.get("date")})
    return out[-max(1, min(limit, 50)):]


@mcp.tool()
async def telegram_setup_check() -> dict:
    """(설정 확인용) 봇 이름과, 메시지를 받을 채팅 ID를 보여준다. TELEGRAM_CHAT_ID 환경변수에 넣어두면 안정적이다."""
    me = (await _api("getMe"))["result"]
    try:
        chat = await _chat_id()
    except RuntimeError as e:
        chat = str(e)
    return {"봇": f"@{me.get('username')}", "채팅ID": chat, "CHAT_ID 환경변수 설정됨": bool(CHAT_ID)}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
