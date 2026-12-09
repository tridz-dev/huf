"""Test-only same-origin proxy: /voice/realtime/* (websocket) -> the sidecar, everything else -> the bench web port.
Usage: python r8_proxy.py LISTEN_PORT WEB_PORT SIDECAR_PORT SITE_HOST [SOCKETIO_PORT]"""
import asyncio, sys
import aiohttp
from aiohttp import web
LISTEN, WEB, SIDE, HOST = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
SIO = int(sys.argv[5]) if len(sys.argv) > 5 else 9120
from multidict import CIMultiDict

async def ws_proxy(request):
    port = SIDE if request.path.startswith("/voice/realtime/") else SIO
    ws_c = web.WebSocketResponse(); await ws_c.prepare(request)
    async with aiohttp.ClientSession() as s:
        async with s.ws_connect(f"http://127.0.0.1:{port}{request.path_qs}", headers={"Cookie": request.headers.get("Cookie", ""), "Host": HOST, "Origin": f"http://{HOST}"}) as ws_s:
            async def up():
                async for m in ws_c:
                    if m.type == aiohttp.WSMsgType.TEXT: await ws_s.send_str(m.data)
                    elif m.type == aiohttp.WSMsgType.BINARY: await ws_s.send_bytes(m.data)
                    else: break
                await ws_s.close()
            async def down():
                async for m in ws_s:
                    if m.type == aiohttp.WSMsgType.TEXT: await ws_c.send_str(m.data)
                    elif m.type == aiohttp.WSMsgType.BINARY: await ws_c.send_bytes(m.data)
                    else: break
                await ws_c.close()
            await asyncio.gather(up(), down(), return_exceptions=True)
    return ws_c

async def http_proxy(request):
    if request.headers.get("Upgrade", "").lower() == "websocket":
        return await ws_proxy(request)
    hdrs = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}
    hdrs["Host"] = HOST
    body = await request.read()
    async with aiohttp.ClientSession(auto_decompress=False) as s:
        async with s.request(request.method, f"http://127.0.0.1:{WEB}{request.path_qs}", headers=hdrs, data=body, allow_redirects=False) as r:
            data = await r.read()
            out = CIMultiDict((k, v) for k, v in r.headers.items() if k.lower() not in ("transfer-encoding", "connection", "content-length"))
            return web.Response(status=r.status, body=data, headers=out)

app = web.Application(client_max_size=64 * 1024 * 1024); app.router.add_route("*", "/{tail:.*}", http_proxy)
web.run_app(app, host="127.0.0.1", port=LISTEN)
