import type { ChatMessage } from "@aurora/ui";
import { useCallback, useRef, useState } from "react";
import { api, useAnalytics } from "../lib/session";

export const SUGGESTIONS = [
  "What is my balance?",
  "How much did I spend last month?",
  "Show unusual expenses",
  "How do I add a payee?",
];

interface SseEvent {
  event: string;
  data: Record<string, unknown>;
}

/** Parse a text/event-stream body incrementally (POST SSE, so EventSource cannot be used). */
export async function* readSse(stream: ReadableStream<Uint8Array>): AsyncGenerator<SseEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    // Normalise after joining: a CRLF can be split across two chunks. A lone trailing CR is
    // kept until the next chunk shows whether an LF follows.
    buf = (buf + decoder.decode(value, { stream: true })).replace(/\r\n|\r(?!$)/g, "\n");
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        // SSE spec: "field: value" with one optional space; data lines join with a newline;
        // lines starting with ":" are comments (keep-alives).
        const colon = line.indexOf(":");
        const field = colon >= 0 ? line.slice(0, colon) : line;
        const raw = colon >= 0 ? line.slice(colon + 1) : "";
        const value = raw.startsWith(" ") ? raw.slice(1) : raw;
        if (field === "event") event = value;
        else if (field === "data") data.push(value);
      }
      if (data.length) yield { event, data: JSON.parse(data.join("\n")) as Record<string, unknown> };
    }
  }
}

/** Conversation state shared by the floating panel and the full-page assistant. */
export function useAssistant() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const conv = useRef<string | null>(null);
  const { analytics } = useAnalytics();

  const send = useCallback(
    async (text: string) => {
      setBusy(true);
      analytics.track("assistant_message");
      const uid = crypto.randomUUID();
      const aid = crypto.randomUUID();
      setMessages((m) => [
        ...m,
        { id: uid, role: "user", content: text },
        { id: aid, role: "assistant", content: "", status: "Thinking…" },
      ]);
      const patch = (p: Partial<ChatMessage>) => setMessages((m) => m.map((x) => (x.id === aid ? { ...x, ...p } : x)));
      try {
        if (!conv.current) {
          const r = await api.intel.POST("/v1/assistant/conversations");
          conv.current = r.data?.id ?? null;
        }
        const r = await api.intel.POST("/v1/assistant/conversations/{conversation_id}/messages", {
          params: { path: { conversation_id: conv.current! } },
          body: { content: text },
          parseAs: "stream",
        });
        if (!r.data) throw new Error("no stream");
        let content = "";
        for await (const ev of readSse(r.data)) {
          if (ev.event === "tool_status") patch({ status: String(ev.data["status"]) });
          else if (ev.event === "text_delta") {
            content += String(ev.data["text"]);
            patch({ content, status: null });
          } else if (ev.event === "done") patch({ messageId: String(ev.data["message_id"]), status: null });
          else if (ev.event === "error") patch({ content: String(ev.data["detail"]), status: null });
        }
      } catch (e) {
        const detail = e instanceof Error && "detail" in e ? String((e as { detail: string }).detail) : "";
        patch({ content: detail || "The assistant is unavailable right now. Please try again.", status: null });
      } finally {
        setBusy(false);
      }
    },
    [analytics],
  );

  const rate = useCallback(async (messageId: string, rating: "UP" | "DOWN") => {
    setMessages((m) => m.map((x) => (x.messageId === messageId ? { ...x, rating } : x)));
    await api.intel.POST("/v1/assistant/messages/{message_id}/feedback", {
      params: { path: { message_id: messageId } },
      body: { rating },
    });
  }, []);

  const clear = useCallback(async () => {
    const id = conv.current;
    conv.current = null;
    setMessages([]);
    if (id)
      await api.intel.DELETE("/v1/assistant/conversations/{conversation_id}", {
        params: { path: { conversation_id: id } },
      });
  }, []);

  return { messages, busy, send, rate, clear };
}
