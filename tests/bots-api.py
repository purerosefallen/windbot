"""Exercise the built server-mode image, including the exact cached response body."""
import argparse
import http.client
import subprocess
import tempfile
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("image")
parser.add_argument("cards", type=Path)
args = parser.parse_args()


def docker(*cmd):
    return subprocess.check_output(["docker", *cmd], text=True).strip()


with tempfile.TemporaryDirectory() as directory:
    catalog = Path(directory, "bots.json")
    first = '{ "windbots": [ {"name": "测试", "deck": "Burn"} ] }\r\n'.encode()
    second = b'{ "windbots": [] }\n'
    catalog.write_bytes(first)
    container = docker("run", "-d", "-p", "127.0.0.1::2399", "-v",
                       f"{directory}:/catalog:ro", "-v",
                       f"{args.cards.resolve()}:/windbot/cards.cdb:ro",
                       "--entrypoint", "sh", args.image, "-c",
                       "ln -sf /catalog/bots.json /windbot/bots.json && exec mono WindBot.exe ServerMode=true ServerPort=2399")
    try:
        def request(path="/bots", headers=None):
            port = int(docker("port", container, "2399/tcp").split(":")[-1])
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                connection.request("GET", path, headers=headers or {})
                response = connection.getresponse()
                return response.status, response.getheader("Content-Type"), response.read()
            finally:
                connection.close()

        def ready(expected):
            deadline = time.monotonic() + 30
            while True:
                try:
                    status, mime, body = request()
                    assert status == 200 and mime.startswith("application/json") and body == expected
                    return
                except (OSError, http.client.HTTPException):
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.2)

        ready(first)
        catalog.write_bytes(second)
        ready(first)
        docker("restart", container)
        ready(second)
        catalog.unlink()
        docker("restart", container)
        ready(b'{"windbots":[]}')
        assert request("/?name=Probe&deck=Burn&host=127.0.0.1&port=1")[0] == 200
        assert request("/?deck=Burn", {"Upgrade": "websocket", "Connection": "Upgrade",
                       "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="})[0] == 101
        print("WindBot catalog bytes, reload, absence, HTTP summon and WS upgrade passed")
    finally:
        docker("rm", "-f", container)
