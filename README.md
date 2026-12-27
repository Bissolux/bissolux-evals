# Bissolux Evals

Small, inspectable AI evaluations for local experiments. Check saved predictions, run the same prompts against a loopback model server, and see which individual tasks changed. The core uses Python 3.11+ and its standard library. No package installation, tokens or download step is required.

[Lab and interactive examples](https://bissolux.com/en/lab/benchmark) · [Deutsche Übersicht](https://bissolux.com/lab/benchmark) · [Rasengan adapter](integrations/rasengan/README.md)

## First run

From the checkout or extracted archive, run

```sh
python -B -m unittest -q
python evals.py demo
python evals.py prompts --domain tools
```

The demo feeds reference answers back to the grader. It checks the harness itself. Never report that output as a model score.

### Score saved answers

Create a UTF-8 file named `answers.jsonl` with one record per line. This short example includes a mistake on the last line.

```json
{"id":"arith-1","output":67}
{"id":"arith-2","output":423}
{"id":"arith-3","output":7}
{"id":"arith-4","output":8}
```

```sh
python evals.py score --domain math --file answers.jsonl > first.json
```

Three items should pass. Change the last answer to 9, then run

```sh
python evals.py score --domain math --file answers.jsonl > second.json
python compare.py first.json second.json
```

You should see `arith-4` under `gained`. The comparison requires completed task groups with matching version, IDs and adapter settings. It rejects self-checks, missing results and transport errors. Keep the same input recordings and settings when comparing runs.

The score command also reads stdin. The two fields are required. Duplicate keys, nonfinite numbers, duplicate IDs, out-of-scope IDs and records over 65,536 bytes including the line ending are rejected. Missing predictions count against coverage and stay in the denominator. The CLI exits with 0 for all passed, 1 for mismatches, missing answers or model errors, and 2 for invalid input or setup. Keep the original predictions if you need to inspect them later. Reports omit raw model output.

### Run a local model

Start a trusted local OpenAI-compatible chat completions server yourself. Supply its port and your local model ID. For example,

```sh
python evals.py run --domain language --domain math --model example --endpoint http://127.0.0.1:8080/v1/chat/completions > trial.json
```

Only the literal loopback URL shape above is accepted. The client sends one request per item. It does not follow redirects, use environment proxies, supply credentials, or execute tool calls. The endpoint must return a single JSON value as message content. A locally hosted proxy can still forward your inputs elsewhere. Verify the server before supplying recordings. No model or endpoint is bundled.

## What v1 checks

| Domain | Items | What counts |
| --- | ---: | --- |
| language | 4 | Short extraction or reasoning in English and German. Strings ignore outer spaces and letter case. |
| math | 4 | Exact integer answers. |
| routing | 6 | One category per request. This measures selection only. |
| tools | 4 | Exact names and argument objects for synthetic look and done requests. |
| images | 3 | Exact 5 by 5 binary pixel masks generated as JSON. |
| 3d | 3 | Eight unique integer corner triples, independent of order. |
| multimodal | 3 | Count colored cells in a synthetic PNG given a text prompt. |
| speech | 3 | Exact English transcripts, ignoring case and punctuation. |

The default is 27 items. Add the three speech tasks with `--audio-dir` or select domains with repeated `--domain`. All 30 cases and grading references are inspectable in [suite.py](suite.py). A model can memorize this public set. Use it for smoke tests and regression checks. Assess visual quality, geometry, natural speech, tool execution and real-world agent behavior in separate studies. These experiments do not establish broad intelligence. Bissolux's previous research results were measured with different tests.

### Speech fixtures

Use recordings you have permission to process. Record one phrase per file in a dedicated directory. Use 16-bit mono PCM WAV, up to 30 seconds and 4 MB per file.

| Filename | Words |
| --- | --- |
| speech-1.wav | read the blue label |
| speech-2.wav | send the draft on friday |
| speech-3.wav | turn left after the bridge |

```sh
python evals.py prompts --domain speech --audio-dir ./recordings
```

The prompts and run commands embed the audio in the input, so treat exported prompts as private. Score and demo work on transcript text only and never open recordings. Supply the same recordings for every model in a comparison.

### Optional Rasengan support

Build the [offline connector](integrations/rasengan/README.md) using your own trusted copy of Rasengan.Core, then run

```sh
python evals.py demo --domain tools --rasengan integrations/rasengan/bin/Release/net10.0/RasenganCheck.dll
```

For real predictions replace `demo` with `score --file calls.jsonl`. A tool answer must match the reference and be accepted by the parser. Only load a connector you built and trust. Parsing does not grant desktop control. Rasengan is a separate project under its own license and is not included in this repository.

## License

The original harness and connector source are released under [MIT](LICENSE).
