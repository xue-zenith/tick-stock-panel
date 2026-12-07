"""开放事件流 — SSE 短期票据 + /api/events 订阅端点。

EventSource 规范不能携带 Authorization 头, Token 调用方走两步:
  POST /api/events/ticket   (Bearer, 任意 scope) → 一次性票据 (60s)
  GET  /api/events?ticket=… (EventSource)         → 按 scope 过滤的事件流

GET /api/events 在访问中间件白名单内 (票据即凭证, 不走密码会话);
票据校验失败立即 401, 成功则流式推送: hello 帧 → 事件 + 15s 心跳。
"""
from __future__ import annotations

import asyncio
import contextlib
import queue
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.services import event_tickets
from app.services.events import bus, sse_format

router = APIRouter(prefix="/api/events", tags=["events"])

_HEARTBEAT_S = 15.0


@router.post("/ticket")
def issue_ticket(request: Request):
    """登录会话或 Bearer Token → 一次性 SSE 票据。"""
    # 认证与限流已在网关中间件完成 (scope 规则 "*"); 端点内再验一次
    # 明文是为了拿到 Token 记录、让票据继承 scope (不放大权限)。
    authz = request.headers.get("authorization", "")
    plaintext = authz[len("Bearer "):].strip() if authz.startswith("Bearer ") else ""

    from app.services import api_tokens
    from app.services import auth as auth_service
    from app.services.api_gateway import is_local_network

    scopes: list[str]
    if plaintext:
        record = api_tokens.verify_token(request.app.state.repo.store.data_dir, plaintext)
        if record is None:
            raise HTTPException(status_code=401, detail="API Token 无效或已吊销")
        scopes = list(record.get("scopes", []))
    else:
        session = request.cookies.get("tf_session")
        local_unconfigured = (
            not auth_service.is_configured()
            and request.client is not None
            and is_local_network(request.client.host)
        )
        if not ((session and auth_service.is_valid_session(session)) or local_unconfigured):
            raise HTTPException(status_code=401, detail="未登录或会话已过期")
        # UI 会话与主站权限一致；外部 Token 仍严格继承其 scopes。
        scopes = ["*"]
    try:
        ticket, ttl = event_tickets.issue(scopes)
    except RuntimeError as e:
        raise HTTPException(status_code=429, detail=str(e)) from e
    return {"ticket": ticket, "expires_in": int(ttl), "stream": "/api/events?ticket=" + ticket}


@router.get("")
async def event_stream(ticket: str = ""):
    """SSE 事件流; 票据一次性, 重连需 POST /ticket 换新。"""
    scopes = event_tickets.consume(ticket) if ticket else None
    if scopes is None:
        return JSONResponse(status_code=401, content={"detail": "票据无效、已使用或过期"})

    # 事件驱动消费 (零常驻线程): bus 投递后经 call_soon_threadsafe 唤醒本连接的
    # asyncio.Event —— 事件毫秒级送达, 空闲连接既不忙轮询、也不像 to_thread(q.get)
    # 方案那样每个空闲连接常驻占用线程池工作线程 (该池与全部同步端点共享)。
    # 客户端断开时本 async 任务被取消, 订阅在 finally 注销。
    loop = asyncio.get_running_loop()
    wake = asyncio.Event()

    def _notify() -> None:
        # 发布线程调用; loop 已关闭 (连接刚断开) 时安全吞掉
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(wake.set)

    q = bus.subscribe(notify=_notify)

    async def gen():
        allowed = ("*", *scopes)
        try:
            yield sse_format({"type": "hello", "scope": "*", "data": {"scopes": scopes}, "ts": time.time()})
            last_send = time.monotonic()
            while True:
                # 等唤醒或超时; 超时即为心跳检查点 (逐连接 15s 心跳语义不变)。
                # 必须吞掉空闲超时: wait_for 超时走异常路径, 未捕获会杀死整条
                # SSE 连接 (旧实现靠 except queue.Empty 进入 ping 分支)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(wake.wait(), timeout=_HEARTBEAT_S)
                wake.clear()
                while True:
                    try:
                        event = q.get_nowait()
                    except queue.Empty:
                        break
                    if event["scope"] in allowed:
                        yield sse_format(event)
                        last_send = time.monotonic()
                if time.monotonic() - last_send >= _HEARTBEAT_S:
                    yield ": ping\n\n"  # SSE 注释帧 — 保活, 不产生 EventSource 事件
                    last_send = time.monotonic()
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
