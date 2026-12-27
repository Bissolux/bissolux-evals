# Rasengan offline parser check

This optional adapter asks Rasengan's public `MistralVisionAgentClient.ParseToolCall` method to parse a proposed call. It compares the resulting ID, action kind and text with the supplied values. It never dispatches actions, captures a screen, launches the desktop client or contacts a model. Acceptance measures compatibility with this restricted parser contract. It says nothing about whether an action would succeed.

## Build and verify

Use the .NET 10 SDK and a trusted, separately obtained build of `Rasengan.Core.dll`. The library is governed by [Rasengan's own terms](https://github.com/WhiteCranee/Rasengan/blob/main/LICENSE). No Rasengan source or binary is shipped with this adapter. The local build copies the referenced library beside the executable for use on your machine. Keep build products out of distributions.

From this directory, replace the sample library path and run the following commands. The project's NuGet configuration clears all package sources. Python 3 is only needed for the contract checks.

```sh
dotnet build RasenganCheck.csproj -c Release "-p:RasenganCore=/absolute/path/to/Rasengan.Core.dll"
python -B check_adapter.py
dotnet bin/Release/net10.0/RasenganCheck.dll
```

The check suite passed all 23 cases with Rasengan.Core from checkout `a82312b` and .NET SDK 10.0.405. The cases include both allowed calls, duplicate keys, extra properties, invalid UTF-8, malformed records and recovery after an oversized line. Rerun after changing library versions.

## JSON Lines

Write one UTF-8 JSON object per line to standard input. Each object has exactly `id` and `output`. A valid ID is a nonblank string of up to 128 UTF-16 code units without control characters. Use opaque IDs since valid IDs are echoed. The only supported forms are shown below.

```jsonl
{"id":"a","output":{"name":"done","arguments":{"summary":"Sample complete"}}}
{"id":"b","output":{"name":"look","arguments":{"reason":"Inspect the sample frame"}}}
```

Each argument must be a nonblank string. Fields and names are case-sensitive. One result is written per input line, in order.

```jsonl
{"id":"a","accepted":true}
{"id":"b","accepted":true}
```

Invalid records yield `accepted: false`. An unparseable record, duplicate key, invalid ID or line longer than 65,536 bytes before LF yields an empty ID. Parser diagnostics and candidate text are omitted from responses. If the process fails, treat the batch as unavailable.
