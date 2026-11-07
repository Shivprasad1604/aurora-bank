import { readSse } from "./assistant";

/** A stream that delivers `parts` as separate chunks (bytes may split mid-character). */
function chunks(parts: Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(c) {
      for (const p of parts) c.enqueue(p);
      c.close();
    },
  });
}
const enc = (s: string) => new TextEncoder().encode(s);

async function collect(stream: ReadableStream<Uint8Array>) {
  const out = [];
  for await (const e of readSse(stream)) out.push(e);
  return out;
}

describe("readSse", () => {
  it("parses several events from one chunk", async () => {
    const body = 'event: text_delta\ndata: {"text":"Hi"}\n\nevent: done\ndata: {"message_id":"m1"}\n\n';
    expect(await collect(chunks([enc(body)]))).toEqual([
      { event: "text_delta", data: { text: "Hi" } },
      { event: "done", data: { message_id: "m1" } },
    ]);
  });

  it("handles CRLF line endings split across chunks", async () => {
    // sse-starlette separates with \r\n; the boundary falls between \r and \n.
    const parts = ['event: text_delta\r\ndata: {"text":"a"}\r', "\n\r", "\nevent: done\r\ndata: {}\r\n\r\n"];
    expect(await collect(chunks(parts.map(enc)))).toEqual([
      { event: "text_delta", data: { text: "a" } },
      { event: "done", data: {} },
    ]);
  });

  it("decodes a multi-byte character split across chunks", async () => {
    const bytes = enc('data: {"text":"₹1,234"}\n\n');
    const cut = bytes.indexOf(0xe2) + 1; // inside the 3-byte "₹"
    expect(await collect(chunks([bytes.slice(0, cut), bytes.slice(cut)]))).toEqual([
      { event: "message", data: { text: "₹1,234" } },
    ]);
  });

  it("ignores comments and keep-alives, and joins multi-line data", async () => {
    const body = ': ping\n\nevent: tool_status\ndata: {"tool":\ndata: "get_balances"}\n\n';
    expect(await collect(chunks([enc(body)]))).toEqual([{ event: "tool_status", data: { tool: "get_balances" } }]);
  });

  it("drops an unterminated trailing event (the stream ended mid-event)", async () => {
    expect(await collect(chunks([enc('data: {"text":"partial"}')]))).toEqual([]);
  });
});
