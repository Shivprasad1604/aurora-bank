import { ChatPanel } from "@aurora/ui";
import { PageTitle, useDocumentTitle } from "../lib/query";
import { SUGGESTIONS } from "./assistant";
import { useSharedAssistant } from "./Layout";

export default function AssistantPage() {
  useDocumentTitle("Assistant");
  const a = useSharedAssistant();
  return (
    <div className="stack">
      <PageTitle
        title="Aurora assistant"
        lead="Ask about your balances, spending, alerts and Aurora products. Answers use only your own data and can't move money."
      />
      <ChatPanel
        full
        messages={a.messages}
        busy={a.busy}
        suggestions={[...SUGGESTIONS, "Can I afford a personal loan of 3 lakh?", "Why was my payment held?"]}
        onSend={(t) => void a.send(t)}
        onRate={(id, r) => void a.rate(id, r)}
        onClear={() => void a.clear()}
      />
    </div>
  );
}
