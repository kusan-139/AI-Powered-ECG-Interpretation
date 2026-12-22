"""Windows-only TCP bridge from [::1]:8443 to the WSL IPv4 loopback mapping.

No TLS termination, request parsing, credentials or application logging.
"""
import asyncio
from pathlib import Path
import socket
import ssl
import sys

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".runtime/staging"
PORT = 8443
LIMIT = 28


async def copy_stream(reader, writer):
    while chunk := await asyncio.wait_for(reader.read(65536), 45):
        writer.write(chunk)
        await asyncio.wait_for(writer.drain(), 15)
    if writer.can_write_eof():
        writer.write_eof()


class Loopback:
    def __init__(self, target_port):
        self.port = target_port
        self.active = 0

    async def accept(self, reader, writer):
        if self.active >= LIMIT or writer.get_extra_info("peername")[0] != "::1":
            writer.close()
            return
        self.active += 1
        upstream = None
        tasks = []
        try:
            response, upstream = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", self.port, family=socket.AF_INET), 3)
            tasks = [asyncio.create_task(copy_stream(reader, upstream)),
                     asyncio.create_task(copy_stream(response, writer))]
            await asyncio.gather(*tasks)
        except (OSError, TimeoutError, RuntimeError):
            # A closed browser or unavailable backend releases its slot.
            pass
        finally:
            for task in tasks:
                task.cancel()
            if upstream:
                upstream.close()
            writer.close()
            self.active -= 1

    async def listen(self, port):
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            if sys.platform == "win32":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("::1", port))
            sock.setblocking(False)
            return await asyncio.start_server(self.accept, sock=sock, backlog=LIMIT)
        except BaseException:
            sock.close()
            raise


async def serve():
    # Authenticate the existing IPv4 gateway before opening the IPv6 listener.
    context = ssl.create_default_context(cafile=str(PRIVATE / "localhost.crt"))
    with socket.create_connection(("127.0.0.1", PORT), timeout=4) as raw:
        with context.wrap_socket(raw, server_hostname="localhost"):
            pass
    async with await Loopback(PORT).listen(PORT):
        while not (PRIVATE / "https-ipv6.stop").exists():
            await asyncio.sleep(.3)


if __name__ == "__main__":
    if sys.platform != "win32" or ROOT.drive.lower() != "d:" or Path.cwd() != ROOT:
        raise SystemExit("Expected the private Windows repository on D")
    asyncio.run(serve())
