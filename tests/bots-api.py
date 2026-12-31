"""Exercise the built server-mode image, including the exact cached response body."""
import argparse
import http.client
import json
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
    fallback = Path(directory, "fallback.json")
    fallback.write_bytes(second)
    catalog.write_bytes(first)
    container = docker("run", "-d", "-p", "127.0.0.1::2399", "-v",
                       f"{directory}:/catalog:ro", "-v",
                       f"{args.cards.resolve()}:/windbot/cards.cdb:ro",
                       "--entrypoint", "sh", args.image, "-c",
                       "ln -sf /catalog/fallback.json /windbot/bots.json && cd /catalog && exec mono /windbot/WindBot.exe ServerMode=true ServerPort=2399 DbPath=/windbot/cards.cdb")
    try:
        def request(path="/bots", headers=None, method="GET"):
            port = int(docker("port", container, "2399/tcp").split(":")[-1])
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                connection.request(method, path, headers=headers or {})
                response = connection.getresponse()
                return response.status, response.getheader("Content-Type"), response.read()
            finally:
                connection.close()

        def ready(expected):
            deadline = time.monotonic() + 30
            while True:
                try:
                    status, mime, body = request()
                    assert status == 200 and mime.startswith("application/json")
                    if expected is None:
                        bots = json.loads(body)["windbots"]
                        assert bots and all(bot["deck"] and bot["name"] == "WindBot"
                                            and bot["dialog"] == "default" for bot in bots)
                    else:
                        assert body == expected
                    assert request("/bots.json") == (status, mime, body)
                    for path in ("/bots", "/bots.json"):
                        assert request(path, method="HEAD") == (200, mime, b"")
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
        fallback.write_bytes(first)
        docker("restart", container)
        ready(first)
        fallback.unlink()
        ready(first)
        docker("restart", container)
        ready(None)
        catalog.write_bytes(first)
        ready(None)
        assert request("/runbot?name=Probe&deck=Burn&host=127.0.0.1&port=1")[0] == 400
        assert request("/runbot?name=Probe&deck=Burn&host=127.0.0.1&port=1&password=room")[0] == 200
        assert request("/logs/invalid/save", method="POST")[0] == 400
        assert request("/logs/" + "a" * 32, method="DELETE")[0] == 409
        assert request("/?name=Probe&deck=Burn&host=127.0.0.1&port=1")[0] == 200
        upgrade = {"Upgrade": "websocket", "Connection": "keep-alive, Upgrade",
                   "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
        for path in ("/runbot", "/"):
            assert request(path + "?deck=Burn", upgrade)[0] == 101
        assert request("/runbot?deck=Burn", dict(upgrade, Connection="close"))[0] == 400
        assert request("/runbot?deck=Burn", {**upgrade, "Sec-WebSocket-Version": "12"})[0] == 426
        assert request("/runbot?deck=DefinitelyMissing", upgrade)[0] == 404
        assert request("/runbot?deck=Burn")[0] == 400
        assert request("/bots", upgrade)[0] == 200
        print("WindBot catalog bytes, reload, absence, HTTP summon and WS upgrade passed")
    finally:
        docker("rm", "-f", container)
