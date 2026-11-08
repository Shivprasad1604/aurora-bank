// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  AppShell,
  Card,
  ChatPanel,
  ConfirmDialog,
  ConsentBanner,
  DateRangePicker,
  Drawer,
  EmptyState,
  Field,
  FilterBar,
  Skeleton,
  StatTile,
  Stepper,
  Timeline,
  ToastProvider,
  useToast,
} from "./index";

describe("layout and display components", () => {
  it("AppShell provides landmarks and a skip link", () => {
    render(
      <AppShell brand="Aurora Bank" nav={<a href="/app">Home</a>} actions={<button type="button">Sign out</button>}>
        <p>Body</p>
      </AppShell>,
    );
    expect(screen.getByRole("main")).toHaveTextContent("Body");
    expect(screen.getByRole("navigation")).toBeInTheDocument();
    expect(screen.getByText(/skip to main content/i)).toBeInTheDocument();
  });

  it("Card labels its region by its title; StatTile is a labelled group", () => {
    render(
      <>
        <Card title="Balances" action={<button type="button">More</button>}>
          content
        </Card>
        <StatTile label="Health score" value="72" hint="Good" tone="success" />
      </>,
    );
    expect(screen.getByRole("region", { name: "Balances" })).toHaveTextContent("content");
    expect(screen.getByRole("group", { name: "Health score" })).toHaveTextContent("72");
  });

  it("Timeline, Skeleton, EmptyState and Stepper render accessible structure", () => {
    render(
      <>
        <Timeline items={[{ id: "1", title: "Created", meta: "today", body: "by you" }]} />
        <Skeleton lines={2} label="Loading balances" />
        <EmptyState title="No payees yet" action={<button type="button">Add payee</button>}>
          Add one to start.
        </EmptyState>
        <Stepper steps={["From", "To", "Amount"]} current={1} />
      </>,
    );
    expect(screen.getAllByRole("listitem").some((li) => li.textContent?.includes("Created"))).toBe(true);
    expect(screen.getByText("Loading balances")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "No payees yet" })).toBeInTheDocument();
    expect(document.querySelector("[aria-current=step]")).toHaveTextContent("To");
  });

  it("Field wires label, hint and error to the control", () => {
    render(
      <Field label="Amount (₹)" hint="Up to ₹2,00,000" error="Enter an amount">
        {({ id, describedBy, invalid }) => <input id={id} aria-describedby={describedBy} aria-invalid={invalid} />}
      </Field>,
    );
    const input = screen.getByLabelText("Amount (₹)");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription(/Up to ₹2,00,000/);
    expect(screen.getByText("Enter an amount")).toBeInTheDocument();
  });
});

describe("interactive components", () => {
  it("FilterBar is a labelled search region and DateRangePicker reports both ends", async () => {
    const onChange = vi.fn();
    render(
      <FilterBar label="Transaction filters">
        <DateRangePicker from="2026-10-01" to="2026-10-31" onChange={onChange} />
      </FilterBar>,
    );
    expect(screen.getByRole("search", { name: "Transaction filters" })).toBeInTheDocument();
    const [from] = screen.getAllByDisplayValue(/2026-10-/);
    await userEvent.clear(from!);
    await userEvent.type(from!, "2026-10-05");
    expect(onChange).toHaveBeenCalled();
    expect(onChange.mock.calls.at(-1)![0]).toHaveProperty("to", "2026-10-31");
  });

  it("ConfirmDialog confirms and cancels", async () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmDialog
        open
        title="Delete payee?"
        confirmLabel="Delete"
        tone="danger"
        onConfirm={onConfirm}
        onCancel={onCancel}
      >
        This cannot be undone.
      </ConfirmDialog>,
    );
    const dialog = screen.getByRole("dialog", { hidden: true });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete", hidden: true }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel", hidden: true }));
    expect(onConfirm).toHaveBeenCalledOnce();
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("Drawer shows its title and closes", async () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <Drawer open title="Transaction details" onClose={onClose}>
        details
      </Drawer>,
    );
    expect(screen.getByText("Transaction details")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /close/i, hidden: true }));
    expect(onClose).toHaveBeenCalled();
    rerender(
      <Drawer open={false} title="Transaction details" onClose={onClose}>
        details
      </Drawer>,
    );
  });

  it("ConsentBanner offers accept, manage and decline", async () => {
    const actions = { onAccept: vi.fn(), onManage: vi.fn(), onDecline: vi.fn() };
    render(<ConsentBanner {...actions} />);
    const region = screen.getByRole("region", { name: "Privacy choices" });
    for (const b of within(region).getAllByRole("button")) await userEvent.click(b);
    expect(actions.onAccept).toHaveBeenCalled();
    expect(actions.onManage).toHaveBeenCalled();
    expect(actions.onDecline).toHaveBeenCalled();
  });

  it("ToastProvider announces messages politely", () => {
    function Trigger() {
      const toast = useToast();
      return (
        <button type="button" onClick={() => toast("Payment sent")}>
          go
        </button>
      );
    }
    render(
      <ToastProvider>
        <Trigger />
      </ToastProvider>,
    );
    act(() => screen.getByRole("button", { name: "go" }).click());
    expect(screen.getByText("Payment sent")).toBeInTheDocument();
  });

  it("ChatPanel sends messages, offers suggestions and rates answers", async () => {
    Element.prototype.scrollTo = () => {};
    const handlers = { onSend: vi.fn(), onRate: vi.fn(), onClear: vi.fn(), onClose: vi.fn() };
    const { rerender } = render(
      <ChatPanel messages={[]} busy={false} suggestions={["How much did I spend?"]} {...handlers} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "How much did I spend?" }));
    await userEvent.type(screen.getByLabelText("Message"), "Hello{Enter}");
    expect(handlers.onSend).toHaveBeenNthCalledWith(1, "How much did I spend?");
    expect(handlers.onSend).toHaveBeenNthCalledWith(2, "Hello");
    rerender(
      <ChatPanel
        messages={[
          { id: "1", role: "user", content: "Hello" },
          { id: "2", role: "assistant", content: "You spent **₹3,800**.", messageId: "m-2", rating: null },
        ]}
        busy={false}
        suggestions={[]}
        {...handlers}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Helpful" }));
    await userEvent.click(screen.getByRole("button", { name: "Not helpful" }));
    await userEvent.click(screen.getByRole("button", { name: "Close assistant" }));
    expect(handlers.onRate).toHaveBeenCalledWith("m-2", "UP");
    expect(handlers.onRate).toHaveBeenCalledWith("m-2", "DOWN");
    expect(handlers.onClose).toHaveBeenCalled();
    expect(screen.getByText("₹3,800")).toBeInTheDocument();
  });
});
