"""Offline conformance tests for the public task suite and JSONL scorer."""

import base64
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zlib

import evals
import suite


CASES = {case.id: case for case in suite.CASES}


def row(key, output):
    return (json.dumps({"id": key, "output": output}) + "\n").encode("utf-8")


def pcm_fixture(frames=80, channels=1, width=2):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((channels, width, 8000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes([7]) * frames * channels * width)
    return buf.getvalue()


class PredictionInputTests(unittest.TestCase):
    def parse(self, blob):
        return evals.read_predictions(io.BytesIO(blob), [CASES["read-1"], CASES["read-2"]])

    def test_subset_unordered_and_unterminated_last_line(self):
        self.assertEqual(self.parse(b""), {})
        self.assertEqual(self.parse(row("read-2", False) + row("read-1", "Friday").rstrip()),
                         {"read-1": "Friday", "read-2": False})

    def test_invalid_records_are_rejected_without_reproducing_their_contents(self):
        for invalid in [
            b"\n", b"[]", b"null", b"{", b'{"id":"read-2"}',
            b'{"id":"read-2","output":"\xff"}',
            b'{"id":"read-2","output":false,"extra":"private"}',
            b'{"id":"read-2","output":false} {}',
            b'{"id":"read-2","id":"read-2","output":true}',
            b'{"id":"read-2","output":true,"output":false}',
            b'{"id":"read-2","output":{"nested":[{"k":true,"k":false}]}}',
            row("read-1", "private"), row("outside-selection", "private"),
            row(["read-2"], "private"), row(None, "private"),
        ]:
            with self.subTest(case=invalid):
                with self.assertRaisesRegex(ValueError, "line 2$") as exc:
                    self.parse(row("read-1", "Friday") + invalid)
                self.assertNotIn("private", str(exc.exception))

    def test_nonfinite_numbers_rejected_even_when_nested(self):
        for number in [b"NaN", b"Infinity", b"-Infinity", b"1e500", b"-1e500"]:
            with self.subTest(number=number), self.assertRaises(ValueError):
                self.parse(b'{"id":"read-2","output":{"values":[' + number + b']}}')

    def test_byte_limit_and_excess_nesting(self):
        raw = row("read-1", "")
        size = 65536 - len(raw)
        accepted = row("read-1", "a" * size)
        self.assertEqual(len(accepted), 65536)
        self.assertEqual(len(self.parse(accepted)["read-1"]), size)
        with self.assertRaises(ValueError):
            self.parse(row("read-1", "a" * (size + 1)))
        with self.assertRaises(ValueError):
            self.parse(b'{"id":"read-1","output":"' + ("é" * 32768).encode("utf-8") + b'"}')
        with self.assertRaises(ValueError):
            self.parse(b'{"id":"read-1","output":' + b"[" * 12000 + b"0" + b"]" * 12000 + b"}")


class GradingTests(unittest.TestCase):
    def test_suite_is_repeatable_and_has_unique_ids(self):
        self.assertEqual(suite.build(), suite.CASES)
        self.assertEqual(len(CASES), len(suite.CASES))
        self.assertEqual({case.domain for case in suite.CASES}, set(suite.DOMAINS))
        for case in suite.CASES:
            with self.subTest(case=case.id):
                self.assertTrue(evals.matches(case, json.loads(json.dumps(case.answer))))
                self.assertFalse(evals.matches(case, None))

    def test_domain_specific_normalization_and_types(self):
        self.assertTrue(evals.matches(CASES["read-1"], "  FRIDAY\n"))
        self.assertFalse(evals.matches(CASES["read-2"], 0))
        self.assertFalse(evals.matches(CASES["read-2"], "false"))
        self.assertTrue(evals.matches(CASES["arith-1"], 82 - 29 + 14))
        self.assertFalse(evals.matches(CASES["arith-1"], "67"))
        self.assertFalse(evals.matches(CASES["route-1"], "Math"))
        self.assertTrue(evals.matches(CASES["speech-1"], "Read the blue label!"))
        self.assertFalse(evals.matches(CASES["speech-1"], "Read the red label!"))

    def test_tool_calls_require_exact_fields_and_never_appear_in_report(self):
        case = CASES["call-1"]
        valid = {"arguments": {"reason": "Read the visible options"}, "name": "look"}
        self.assertTrue(evals.matches(case, valid))
        self.assertFalse(evals.matches(case, dict(valid, metadata="private")))
        invalid = dict(valid, arguments={"reason": "private", "other": 1})
        result = evals.report([case], {case.id: invalid}, "score")
        self.assertEqual(result["items"], [{"id": case.id, "status": "mismatch"}])
        self.assertNotIn("private", json.dumps(result))

    def test_3d_accepts_any_vertex_order_but_requires_unique_integer_triples(self):
        case = CASES["box-2"]
        points = [[x, y, z] for x in (2, 0) for y in (3, 0) for z in (5, 0)]
        self.assertTrue(evals.matches(case, points))
        for bad in [points[:-1], points + [[0, 0, 0]], points[:-1] + [points[0]],
                    points[:-1] + [[0, 0]], points[:-1] + [[0, 0, False]],
                    points[:-1] + [[0.0, 0, 0]], points[:-1] + [[0, 0, -1]]]:
            with self.subTest(point=bad[-1]):
                self.assertFalse(evals.matches(case, bad))

    def test_partial_coverage_preserves_denominator_and_error_categories(self):
        chosen = [CASES["arith-" + str(i)] for i in range(1, 5)]
        report = evals.report(chosen, {"arith-2": 1, "arith-1": 67}, "run", failed={"arith-4"})
        self.assertEqual(report["domains"]["math"], {"total": 4, "passed": 1, "missing": 1, "errors": 1})
        self.assertEqual([x["status"] for x in report["items"]], ["passed", "mismatch", "missing", "errors"])


class MediaTests(unittest.TestCase):
    def test_masks_have_expected_binary_pixels(self):
        for i, shape in enumerate([
            lambda x, y: x == 2 or y == 2,
            lambda x, y: x in (0, 4) or y in (0, 4),
            lambda x, y: x == y,
        ], 1):
            mask = ["".join("1" if shape(x, y) else "0" for x in range(5)) for y in range(5)]
            self.assertTrue(evals.matches(CASES[f"mask-{i}"], mask))
            self.assertFalse(evals.matches(CASES[f"mask-{i}"], mask[:4]))

    def test_png_structure_checksums_and_pixels_match_the_question(self):
        colors = {"b": bytes((5, 85, 235)), "w": b"\xff" * 3, "r": bytes((226, 44, 44))}
        for i, (grid, color) in enumerate([
            (["bwr", "wbb", "rwr"], "blue"), (["rwr", "brb", "rwr"], "red"),
            (["www", "rbr", "wrw"], "blue"),
        ], 1):
            case = CASES[f"vision-{i}"]
            uri = evals.request(case, None)["image"]
            prefix, payload = uri.split(",", 1)
            self.assertEqual(prefix, "data:image/png;base64")
            stream = io.BytesIO(base64.b64decode(payload, validate=True))
            self.assertEqual(stream.read(8), b"\x89PNG\r\n\x1a\n")
            for expected in [b"IHDR", b"IDAT", b"IEND"]:
                length, tag = struct.unpack(">I4s", stream.read(8))
                self.assertEqual(tag, expected)
                data = stream.read(length)
                self.assertEqual(struct.unpack(">I", stream.read(4))[0], zlib.crc32(tag + data))
                if tag == b"IHDR":
                    self.assertEqual(struct.unpack(">IIBBBBB", data), (192, 192, 8, 2, 0, 0, 0))
                elif tag == b"IDAT":
                    raw = zlib.decompress(data)
                    self.assertEqual(len(raw), 192 * 577)
                    for y in range(192):
                        expected_row = b"".join(colors[c] * 64 for c in grid[y // 64])
                        self.assertEqual(raw[y * 577:(y + 1) * 577], b"\0" + expected_row)
                else:
                    self.assertEqual(length, 0)
            self.assertEqual(stream.read(), b"")
            self.assertIn(color, case.prompt)
            self.assertEqual(case.answer, "".join(grid).count(color[0]))

    def test_wav_payload_preserves_pcm_and_drops_trailing_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "speech-1.wav"
            path.write_bytes(pcm_fixture() + b"private trailer")
            audio = evals.request(CASES["speech-1"], directory)["audio"]
            prefix, payload = audio.split(",", 1)
            self.assertEqual(prefix, "data:audio/wav;base64")
            data = base64.b64decode(payload, validate=True)
            self.assertNotIn(b"private", data)
            with wave.open(io.BytesIO(data), "rb") as wav:
                self.assertEqual(wav.getparams()[:4], (1, 2, 8000, 80))
                self.assertEqual(wav.readframes(80), bytes([7]) * 160)

    def test_bad_audio_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "speech-1.wav"
            with self.assertRaises(ValueError):
                evals.sound(path)
            for data in [pcm_fixture(channels=2), pcm_fixture(width=1), pcm_fixture(0),
                         pcm_fixture(240001), pcm_fixture()[:-8], bytes(4_000_001)]:
                with self.subTest(size=len(data)), self.assertRaises(ValueError):
                    path.write_bytes(data)
                    evals.sound(path)


class CommandTests(unittest.TestCase):
    def cli(self, *args, data=b"", status=0):
        proc = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("evals.py")), *args],
                              input=data, capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, status, proc.stderr)
        self.assertNotIn(b"Traceback", proc.stderr)
        return proc

    def test_demo_is_identified_as_a_self_check(self):
        report = json.loads(self.cli("demo").stdout)
        self.assertEqual(report["mode"], "reference_self_check")
        self.assertEqual(report["version"], suite.VERSION)
        self.assertFalse(report["rasengan"])
        self.assertEqual(set(report["domains"]), set(suite.DOMAINS) - {"speech"})
        self.assertEqual([r["id"] for r in report["items"]],
                         [c.id for c in suite.CASES if c.domain != "speech"])
        self.assertTrue(all(r["status"] == "passed" for r in report["items"]))

    def test_prompts_have_no_answer_key(self):
        rows = [json.loads(line) for line in self.cli("prompts", "--domain", "math").stdout.splitlines()]
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(set(r) == {"id", "domain", "prompt"} for r in rows))
        self.cli("prompts", "--domain", "speech", status=2)

    def test_score_from_file_and_partial_stdin(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "predictions.jsonl"
            file.write_bytes(b"".join(row(f"arith-{i}", n) for i, n in enumerate([67, 423, 7, 9], 1)))
            scored = json.loads(self.cli("score", "--domain", "math", "--file", str(file)).stdout)
            self.assertEqual(scored["mode"], "score")
            self.assertEqual(scored["domains"]["math"]["passed"], 4)
        partial = self.cli("score", "--domain", "math", data=row("arith-1", 67), status=1)
        self.assertEqual(json.loads(partial.stdout)["domains"]["math"]["missing"], 3)

    def test_bad_input_yields_no_report_or_private_values(self):
        proc = self.cli("score", "--domain", "math", data=row("read-1", "private value"), status=2)
        self.assertEqual(proc.stdout, b"")
        self.assertNotIn(b"private value", proc.stderr)
        self.cli("demo", "--file", "unused.jsonl", status=2)
        self.cli("run", status=2)


if __name__ == "__main__":
    unittest.main()
