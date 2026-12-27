"""Bissolux Evals. Offline grading by default. No model output is executed."""
from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import wave

from local_model import generate
from suite import CASES, DOMAINS, VERSION, Case


def encode(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, allow_nan=False, separators=(",", ":"))


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def read_predictions(stream, selected):
    allowed = {case.id for case in selected}
    pred = {}
    for number in range(1, len(allowed) + 2):
        line = stream.readline(65537)
        if not line:
            return pred
        try:
            if len(line) > 65536:
                raise ValueError
            row = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
            if not isinstance(row, dict) or set(row) != {"id", "output"}:
                raise ValueError
            key = row["id"]
            if not isinstance(key, str) or key not in allowed or key in pred:
                raise ValueError
            encode(row["output"])  # reject nonfinite numbers
        except (ValueError, RecursionError):
            raise ValueError(f"invalid, unknown or duplicate record on line {number}") from None
        pred[key] = row["output"]
    raise ValueError("too many rows")


def sound(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 4_000_000:
        raise ValueError("provide a regular WAV file up to 4 MB for every speech item")
    data = path.read_bytes()
    with wave.open(io.BytesIO(data), "rb") as wav:
        if (wav.getsampwidth() != 2 or wav.getnchannels() != 1
                or not 0 < wav.getnframes() <= wav.getframerate() * 30):
            raise ValueError("expected 16-bit mono PCM, up to 30 seconds")
        pcm = wav.readframes(wav.getnframes())
        if len(pcm) != wav.getnframes() * 2:
            raise ValueError("incomplete WAV file")
        # Strip container metadata and trailing data before transfer.
        buf = io.BytesIO()
        with wave.open(buf, "wb") as out:
            out.setparams(wav.getparams())
            out.writeframes(pcm)
    return "data:audio/wav;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def request(case, audio_dir):
    item = {"id": case.id, "domain": case.domain,
            "prompt": case.prompt + " Return just one JSON value. Quote strings. No Markdown."}
    if case.image:
        item["image"] = case.image
    if case.domain == "speech":
        if not audio_dir:
            raise ValueError("speech prompts require --audio-dir")
        item["audio"] = sound(audio_dir / (case.id + ".wav"))
    return item


def matches(case: Case, output):
    if case.domain == "3d":
        return (isinstance(output, list) and len(output) == 8
                and all(isinstance(point, list) and len(point) == 3 and
                        all(type(n) is int for n in point) for point in output)
                and sorted(output) == sorted(case.answer))
    if case.domain == "speech":
        return isinstance(output, str) and re.findall(r"\w+", output.casefold()) == case.answer.split()
    if case.domain == "language" and isinstance(case.answer, str):
        return isinstance(output, str) and output.strip().casefold() == case.answer.casefold()
    return encode(output) == encode(case.answer)


def rasengan(dll, rows):
    if dll.name != "RasenganCheck.dll" or not dll.is_file():
        raise ValueError("build the optional RasenganCheck.dll first")
    if not rows:
        return {}
    payload = "".join(encode({"id": key, "output": out}) + "\n" for key, out in rows.items())
    if any(len(line) > 65535 for line in payload.splitlines()):
        raise ValueError("adapter input too long")
    try:
        proc = subprocess.run(["dotnet", str(dll.resolve())], input=payload.encode("ascii"),
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              check=True, timeout=15)
        responses = [json.loads(line, object_pairs_hook=unique) for line in proc.stdout.splitlines()]
        if [r["id"] for r in responses] != list(rows):
            raise ValueError
        if any(set(r) != {"id", "accepted"} or type(r["accepted"]) is not bool for r in responses):
            raise ValueError
        return {r["id"]: r["accepted"] for r in responses}
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        raise ValueError("adapter unavailable or returned invalid acknowledgements") from None


def report(selected, predictions, mode, dll=None, failed=()):
    if dll and not any(c.domain == "tools" for c in selected):
        raise ValueError("--rasengan needs the tools domain")
    decisions = rasengan(dll, {c.id: predictions[c.id] for c in selected
                               if c.domain == "tools" and c.id in predictions}) if dll else {}
    groups, results = {}, []
    for case in selected:
        group = groups.setdefault(case.domain, {"total": 0, "passed": 0, "missing": 0, "errors": 0})
        group["total"] += 1
        status = "missing"
        if case.id in predictions:
            status = "passed" if matches(case, predictions[case.id]) else "mismatch"
            if decisions.get(case.id) is False:
                status = "invalid_call"
        elif case.id in failed:
            status = "errors"
        if status in group:
            group[status] += 1
        results.append({"id": case.id, "status": status})
    return {"version": VERSION, "mode": mode, "rasengan": bool(dll),
            "domains": groups, "items": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prompts", "demo", "score", "run"])
    parser.add_argument("--domain", action="append", choices=DOMAINS)
    parser.add_argument("--file", type=Path, help="UTF-8 predictions for score. Default is stdin")
    parser.add_argument("--audio-dir", type=Path, help="Directory holding your three speech WAV files")
    parser.add_argument("--rasengan", type=Path, help="Path to a trusted local build of RasenganCheck.dll")
    parser.add_argument("--endpoint", help="Explicit loopback chat completions URL for run")
    parser.add_argument("--model")
    args = parser.parse_args()
    if args.mode == "run" and not (args.model and args.endpoint):
        parser.error("run requires --model and --endpoint")
    if args.mode != "run" and (args.model or args.endpoint):
        parser.error("network settings are only allowed for run")
    if args.file and args.mode != "score":
        parser.error("--file is only for score")
    if args.mode == "prompts" and args.rasengan:
        parser.error("--rasengan requires demo, run or score")
    chosen = args.domain or [d for d in DOMAINS if d != "speech" or args.audio_dir]
    cases = [c for c in CASES if c.domain in chosen]
    failed = set()
    if args.mode == "demo":
        predictions = {c.id: c.answer for c in cases}
    elif args.mode == "score":
        if args.file:
            with args.file.open("rb") as f:
                predictions = read_predictions(f, cases)
        else:
            predictions = read_predictions(sys.stdin.buffer, cases)
    else:
        requests = [request(c, args.audio_dir) for c in cases]
        if args.mode == "prompts":
            for item in requests:
                print(encode(item))
            return 0
        predictions = {}
        for item in requests:
            try:
                predictions[item["id"]] = generate(args.endpoint, args.model, item)
            except ValueError:
                failed.add(item["id"])
    mode = "reference_self_check" if args.mode == "demo" else args.mode
    result = report(cases, predictions, mode, args.rasengan, failed)
    if args.mode == "run":
        result["model"] = args.model
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(any(row["status"] != "passed" for row in result["items"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, wave.Error, EOFError, RecursionError) as error:
        print("Cannot complete evaluation. Check the input, audio and adapter settings.", file=sys.stderr)
        if type(error) is ValueError and error.args and str(error).startswith(("invalid, unknown", "--rasengan", "adapter unavailable", "speech prompts", "build the optional")):
            print(str(error), file=sys.stderr)
        sys.exit(2)
