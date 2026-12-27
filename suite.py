"""Small, public diagnostic tasks. All scenes and reference answers are synthetic."""
from __future__ import annotations

import base64
import struct
import zlib
from dataclasses import dataclass
from typing import Any

VERSION = "1.0.0"


@dataclass(frozen=True)
class Case:
    id: str
    domain: str
    prompt: str
    answer: Any
    image: str = ""


def grid_png(cells: list[str]) -> str:
    """Encode a simple RGB test card. No remote or user-provided media."""
    size = 192
    colors = {"b": bytes((5, 85, 235)), "w": b"\xff\xff\xff", "r": bytes((226, 44, 44))}
    pixels = b"".join((b"\x00" + b"".join(colors[c] * 64 for c in row)) * 64 for row in cells)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def build() -> list[Case]:
    tasks = [
        Case("read-1", "language", "Lena declined Thursday and confirmed Friday. Return the confirmed day in English.", "Friday"),
        Case("read-2", "language", "Event record: request approved, then withdrawn. Is the request currently approved? Return a boolean.", False),
        Case("read-3", "language", "Der blaue Ordner liegt unter dem roten. Welche Farbe hat der obere Ordner? Ein deutsches Farbadjektiv in Grundform.", "rot"),
        Case("read-4", "language", "Extract just the invoice ID from 'Client C42 approved invoice A-103 for PO 8'.", "A-103"),
        Case("arith-1", "math", "A rack holds 82 items. Remove 29, then add 14. How many remain?", 67),
        Case("arith-2", "math", "Return the value of 109 + 372 - 58.", 423),
        Case("arith-3", "math", "What is the smallest positive integer that leaves remainder 2 when divided by 5 and 1 when divided by 3?", 7),
        Case("arith-4", "math", "Three groups have 7, 11 and 9 samples. Return the median group size.", 9),
    ]
    routing = [
        ("Calculate 19 times 83.", "math"), ("Convert this table to a JSON object.", "json"),
        ("Write a Python function to pad names.", "code"), ("Who wrote Emma?", "facts"),
        ("If A is before B and B before C, is A before C?", "rules"), ("Tell a bedtime story.", "general"),
    ]
    for i, (prompt, label) in enumerate(routing, 1):
        tasks.append(Case(f"route-{i}", "routing", "Pick one label from math, json, code, facts, rules, general for this request. " + prompt, label))
    # These are inert predictions. Neither the scorer nor the optional bridge dispatches them.
    for i, (name, field, content) in enumerate([
        ("look", "reason", "Read the visible options"), ("done", "summary", "Draft ready"),
        ("look", "reason", "Check the document title"), ("done", "summary", "List reviewed"),
    ], 1):
        intent = "Read the screen" if name == "look" else "Finish the task"
        prompt = ('Choose look(reason) to inspect, or done(summary) to finish. Return a JSON object '
                  'with name and arguments (one field). ' + intent + '. Use this exact field value: ' + content)
        tasks.append(Case(f"call-{i}", "tools", prompt, {"name": name, "arguments": {field: content}}))
    for i, (shape, mask) in enumerate([
        ("a centered plus sign spanning the full width and height", ["00100", "00100", "11111", "00100", "00100"]),
        ("a hollow square along the four outer edges", ["11111", "10001", "10001", "10001", "11111"]),
        ("a diagonal from top left to bottom right", ["10000", "01000", "00100", "00010", "00001"]),
    ], 1):
        tasks.append(Case(f"mask-{i}", "images", "Generate a binary 5x5 image of " + shape +
                          ". One pixel strokes. Return five strings of 0 (background) and 1 (ink) from top to bottom.", mask))
    for i, (x, y, z) in enumerate([(1, 1, 1), (2, 3, 5), (9, 2, 4)], 1):
        points = [[a, b, c] for a in (0, x) for b in (0, y) for c in (0, z)]
        tasks.append(Case(f"box-{i}", "3d", f"Generate all unique corners of the axis-aligned box from (0,0,0) to ({x},{y},{z}). Return an array of 8 integer [x,y,z] triples.", points))
    for i, (grid, key) in enumerate([(["bwr","wbb","rwr"], "blue"), (["rwr","brb","rwr"], "red"), (["www","rbr","wrw"], "blue")], 1):
        answer = sum(row.count(key[0]) for row in grid)
        tasks.append(Case(f"vision-{i}", "multimodal", f"This image is a 3x3 grid of equal squares. How many cells are {key}? Count touching cells separately.", answer, grid_png(grid)))
    for i, text in enumerate(["read the blue label", "send the draft on friday", "turn left after the bridge"], 1):
        tasks.append(Case(f"speech-{i}", "speech", "Transcribe this English recording as a string. Use words only.", text))
    return tasks


CASES = build()
DOMAINS = tuple(dict.fromkeys(c.domain for c in CASES))
