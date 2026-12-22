"""Exercise the byte relay without credentials, Docker or a fixed test port."""
import asyncio
import socket
from unittest.mock import AsyncMock, Mock, patch

from docker.windows_loopback import LIMIT, Loopback


def test_bridge_preserves_binary_stream_and_closes():
    async def run():
        payload = bytes(range(256))*1600

        async def reply(reader, writer):
            request = await reader.readexactly(len(payload))
            writer.write(request[::-1])
            await writer.drain()
            writer.close()

        async with await asyncio.start_server(reply, "127.0.0.1", 0) as upstream:
            target = upstream.sockets[0].getsockname()[1]
            bridge = Loopback(target)
            async with await bridge.listen(0) as server:
                sock = server.sockets[0]
                address, port = sock.getsockname()[:2]
                assert address == "::1" and sock.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY)
                reader, writer = await asyncio.open_connection(address,port)
                writer.write(payload)
                await writer.drain()
                assert await reader.readexactly(len(payload)) == payload[::-1]
                writer.close()
                await writer.wait_closed()
                for _ in range(50):
                    if not bridge.active:
                        break
                    await asyncio.sleep(.01)
                assert bridge.active == 0

    asyncio.run(asyncio.wait_for(run(),timeout=8))


def test_bridge_rejects_foreign_or_over_limit_and_releases_on_failure():
    bridge = Loopback(8443)
    for address,count in (("::2",0),("::1",LIMIT),("::1",0)):
        writer = Mock()
        writer.get_extra_info.return_value = (address,1000)
        bridge.active = count
        with patch("asyncio.open_connection", new_callable=AsyncMock,side_effect=ConnectionRefusedError) as connect:
            asyncio.run(bridge.accept(Mock(),writer))
        if count or address != "::1":
            connect.assert_not_called()
        else:
            connect.assert_awaited_once_with("127.0.0.1",8443,family=socket.AF_INET)
        writer.close.assert_called_once()
        assert bridge.active == count
