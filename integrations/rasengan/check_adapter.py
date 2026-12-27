"""Offline contract check. Run after building the optional Rasengan adapter."""

import json
from pathlib import Path
import subprocess

DLL = Path(__file__).parent / "bin/Release/net10.0/RasenganCheck.dll"


def record(name, arguments, case="case", **extra):
    obj = {"id": case, "output": {"name": name, "arguments": arguments}, **extra}
    return json.dumps(obj, ensure_ascii=False).encode()


def main():
    valid = record("done", {"summary": "Fertig ✓"}, "ok")
    cases = [
        (valid, "ok", True),
        (record("look", {"reason": "Synthetic frame"}), "case", True),
        (record("done", {}), "case", False),
        (record("done", {"reason": "wrong key"}), "case", False),
        (record("look", {"summary": "wrong key"}), "case", False),
        (record("look", {"reason": "   "}), "case", False),
        (record("look", {"reason": "ok", "extra": 0}), "case", False),
        (record("done", {"summary": "ok"}, unexpected=True), "case", False),
        (record("done", {"summary": 42}), "case", False),
        (record("done", {"summary": None}), "case", False),
        (record("done", '{"summary":"nested"}'), "case", False),
        (record("DONE", {"summary": "wrong case"}), "case", False),
        (record("other", {"summary": "unrecognized"}), "case", False),
        (record("done", {"summary": "x"}, " "), "", False),
        (record("done", {"summary": "x"}, "a" * 129), "", False),
        (b'{"id":"a","id":"b","output":{}}', "", False),
        (b'{"id":"x","output":{"name":"done","name":"look"}}', "", False),
        (b'{"id":"x","output":{"name":"done","arguments":{"summary":"a","summary":"a"}}}', "", False),
        (b"", "", False),
        (b"\xff", "", False),
        (b'{"private":"incomplete"', "", False),
        (b"x" * 70000, "", False),
        (valid, "ok", True),  # recovers after oversized record, no final newline
    ]
    completed = subprocess.run(
        ["dotnet", str(DLL)],
        input=b"\r\n".join(line for line, _, _ in cases),
        capture_output=True, timeout=15, check=True,
    )
    if completed.stderr:
        raise RuntimeError("Unexpected adapter diagnostics")
    rows = [json.loads(line) for line in completed.stdout.splitlines()]
    expected = [{"id": uid, "accepted": ok} for _, uid, ok in cases]
    if rows != expected:
        raise RuntimeError("Adapter response contract failed")
    print(f"{len(cases)} adapter checks passed")


if __name__ == "__main__":
    main()
