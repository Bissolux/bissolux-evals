using System.Text.Json;
using Rasengan.Core.Mistral;
using Rasengan.Core.Models;

// Strictly offline. Only parse candidate descriptions, never dispatch actions.
static bool Shape(JsonElement node, params string[] keys) =>
    node.ValueKind == JsonValueKind.Object &&
    node.EnumerateObject().Count() == keys.Length &&
    keys.All(k => node.TryGetProperty(k, out _));

static string? Text(JsonElement node, string key) =>
    node.ValueKind == JsonValueKind.Object &&
    node.TryGetProperty(key, out var value) &&
    value.ValueKind == JsonValueKind.String &&
    value.GetString() is string text && !string.IsNullOrWhiteSpace(text) ? text : null;

static bool Check(string id, JsonElement output)
{
    if (!Shape(output, "name", "arguments")) return false;
    var name = Text(output, "name");
    if (name is not ("look" or "done")) return false;

    string key = name == "look" ? "reason" : "summary";
    var args = output.GetProperty("arguments");
    if (!Shape(args, key) || Text(args, key) is not string expected) return false;

    var action = MistralVisionAgentClient.ParseToolCall(id, name, args.GetRawText());
    if (action is null || action.ToolCallId != id) return false;
    return name == "look"
        ? action.Kind == ActionKind.Look && action.Reason == expected
        : action.Kind == ActionKind.Done && action.Summary == expected;
}

static void Evaluate(ReadOnlyMemory<byte> input)
{
    string id = "";
    bool accepted = false;
    try
    {
        using var doc = JsonDocument.Parse(input, new JsonDocumentOptions
        {
            MaxDepth = 8,
            AllowDuplicateProperties = false
        });
        var root = doc.RootElement;
        if (Text(root, "id") is string key && key.Length <= 128 && !key.Any(char.IsControl))
        {
            id = key;
            accepted = Shape(root, "id", "output") && Check(id, root.GetProperty("output"));
        }
    }
    catch (Exception e) when (e is JsonException or InvalidOperationException or ArgumentException)
    {
        // Never echo model text or parser diagnostics.
    }
    Console.WriteLine(JsonSerializer.Serialize(new { id, accepted }));
}

// Keep memory bounded even if a writer never sends a line terminator.
using var stdin = Console.OpenStandardInput();
byte[] line = new byte[65536], block = new byte[4096];
int count = 0;
bool overflow = false;
while (stdin.Read(block) is int length && length > 0)
{
    for (int i = 0; i < length; i++)
    {
        if (block[i] == '\n')
        {
            Evaluate(line.AsMemory(0, overflow ? 0 : count));
            count = 0;
            overflow = false;
        }
        else if (count < line.Length) line[count++] = block[i];
        else overflow = true;
    }
}
if (count != 0) Evaluate(line.AsMemory(0, overflow ? 0 : count));
