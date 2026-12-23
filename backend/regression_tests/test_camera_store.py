"""take_picture against a small rosbridge stand-in: a good frame becomes a PNG, anything else becomes None."""

import asyncio
import base64
import json
import struct
import zlib

import pytest
import websockets

from stores.ros.camera_store import take_picture, to_png

PIXELS = bytes(range(18))  # 3 x 2, rgb8


def frame(**changes) -> dict:
    data = base64.b64encode(PIXELS).decode()
    return {"width": 3, "height": 2, "step": 9, "encoding": "rgb8", "data": data, **changes}


def picture(*replies, timeout_s=2.0):
    """What take_picture returns when the server answers the subscription with these raw replies."""

    async def run():
        asked = []

        async def serve(ws):
            asked.append(json.loads(await ws.recv()))
            for reply in replies:
                await ws.send(reply)
            await ws.wait_closed()

        async with websockets.serve(serve, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            return await take_picture(f"ws://127.0.0.1:{port}", "husky1", timeout_s), asked

    return asyncio.run(run())


def publish(msg, topic="/husky1/camera/image_raw") -> str:
    return json.dumps({"op": "publish", "topic": topic, "msg": msg})


def pixels_of(png: bytes) -> bytes:
    """Reads the PNG back, checking every chunk's checksum."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    at, chunks = 8, {}
    while at < len(png):
        size = struct.unpack(">I", png[at : at + 4])[0]
        tag, data = png[at + 4 : at + 8], png[at + 8 : at + 8 + size]
        assert struct.unpack(">I", png[at + 8 + size : at + 12 + size])[0] == zlib.crc32(tag + data)
        chunks[tag], at = data, at + 12 + size
    width, height = struct.unpack(">II", chunks[b"IHDR"][:8])
    rows, line = zlib.decompress(chunks[b"IDAT"]), width * 3 + 1
    return b"".join(rows[y * line + 1 : (y + 1) * line] for y in range(height))


def test_the_robots_next_frame_comes_back_as_png():
    png, asked = picture(publish({}, topic="/mir1/camera/image_raw"), publish(frame()))
    assert pixels_of(png) == PIXELS
    assert [(a["op"], a["topic"]) for a in asked] == [("subscribe", "/husky1/camera/image_raw")]


def test_row_padding_is_left_out():
    padded = PIXELS[:9] + b"\xff" * 3 + PIXELS[9:] + b"\xff" * 3
    assert pixels_of(to_png(frame(step=12, data=base64.b64encode(padded).decode()))) == PIXELS


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        "[]",
        publish({}),
        publish(frame(encoding="bayer_rggb8")),
        publish(frame(height=3)),
        publish(frame(data="***")),
    ],
)
def test_a_bad_frame_is_no_picture(reply):
    assert picture(reply)[0] is None


def test_no_frame_in_time_is_no_picture():
    assert picture(timeout_s=0.2)[0] is None


def test_no_rosbridge_is_no_picture():
    assert asyncio.run(take_picture("ws://127.0.0.1:1", "husky1", 1.0)) is None


def test_a_frame_in_fragments_with_listed_pixels_is_joined():  # rosbridge over 1 MB (H12 2026-12-22)
    whole = publish(frame(data=list(PIXELS)))
    cut = [whole[i : i + 40] for i in range(0, len(whole), 40)]
    part = {"op": "fragment", "id": "f", "total": len(cut)}
    png, _ = picture(
        *[json.dumps({**part, "data": d, "num": n}) for n, d in reversed([*enumerate(cut)])]
    )
    assert pixels_of(png) == PIXELS
