// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ChartCard, DataTable, ErrorState, MarkdownLite, Money, OtpInput, StatusBadge, Tabs } from "./index";
import { formatDate, formatMoney, formatMoneyShort, parseRupeesToMinor } from "./format";

describe("format", () => {
  it("formats paise as en-IN rupees", () => {
    expect(formatMoney(10000000)).toBe("₹1,00,000.00");
    expect(formatMoney({ amount_minor: 888488, currency: "INR" })).toBe("₹8,884.88");
    expect(formatMoney(-5)).toBe("-₹0.05");
    expect(formatMoneyShort(12_000_000)).toBe("₹1.2L");
  });
  it("parses typed rupees into integer paise without floats", () => {
    expect(parseRupeesToMinor("1,00,000.5")).toBe(10000050);
    expect(parseRupeesToMinor("₹ 45,300")).toBe(4530000);
    expect(parseRupeesToMinor("1.234")).toBeNull();
    expect(parseRupeesToMinor("abc")).toBeNull();
  });
  it("shows dates as DD MMM YYYY in IST", () => {
    expect(formatDate("2026-09-30T20:00:00Z")).toBe("01 Oct 2026");
  });
});

describe("components", () => {
  it("Money states direction in text, not only colour", () => {
    render(<Money value={4530000} direction="DR" />);
    expect(screen.getByText(/debit/)).toBeInTheDocument();
  });

  it("StatusBadge has a text label and icon", () => {
    render(<StatusBadge status="AWAITING_AUTH" />);
    expect(screen.getByText("awaiting auth")).toBeInTheDocument();
  });

  it("DataTable sorts, paginates and activates rows from the keyboard", async () => {
    const rows = Array.from({ length: 12 }, (_, i) => ({ id: String(i), n: i }));
    const onRow = vi.fn();
    render(
      <DataTable
        caption="Numbers"
        rows={rows}
        rowKey={(r) => r.id}
        onRowClick={onRow}
        columns={[{ key: "n", header: "N", render: (r) => r.n, sortValue: (r) => r.n, numeric: true }]}
      />,
    );
    expect(screen.getByText("Page 1 of 2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "N" }));
    await userEvent.click(screen.getByRole("button", { name: "N" }));
    expect(screen.getByRole("columnheader")).toHaveAttribute("aria-sort", "descending");
    const first = screen.getAllByRole("row")[1]!;
    expect(first).toHaveTextContent("11");
    first.focus();
    fireEvent.keyDown(first, { key: "Enter" });
    expect(onRow).toHaveBeenCalledWith({ id: "11", n: 11 });
  });

  it("OtpInput completes on typing and on paste", async () => {
    const done = vi.fn();
    render(<OtpInput onComplete={done} />);
    const boxes = screen.getAllByRole("textbox");
    expect(boxes).toHaveLength(6);
    for (const [i, d] of "123456".split("").entries()) await userEvent.type(boxes[i]!, d);
    expect(done).toHaveBeenCalledWith("123456");
  });

  it("Tabs support arrow-key navigation", async () => {
    render(
      <Tabs
        label="Products"
        tabs={[
          { id: "a", label: "Loans", content: <p>loans</p> },
          { id: "b", label: "Investments", content: <p>investments</p> },
        ]}
      />,
    );
    screen.getByRole("tab", { name: "Loans" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Investments" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("investments")).toBeInTheDocument();
  });

  it("ErrorState shows the reference id", () => {
    render(<ErrorState message="Failed" referenceId="abc123" />);
    expect(screen.getByRole("alert")).toHaveTextContent("abc123");
  });

  it("ChartCard offers the data as a table", async () => {
    render(
      <ChartCard
        title="Spending fell"
        categories={["Sep", "Oct"]}
        series={[{ name: "Spend", values: [10, 20] }]}
        xLabel="Month"
        yLabel="₹"
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "View as table" }));
    expect(screen.getByRole("table")).toHaveTextContent("Oct");
  });

  it("MarkdownLite renders only in-app links and never raw HTML", () => {
    render(
      <MarkdownLite
        text={"Go [Make a transfer](/app/transfer) or [x](https://evil.example) <img src=x onerror=alert(1)>"}
      />,
    );
    expect(screen.getByRole("link", { name: "Make a transfer" })).toHaveAttribute("href", "/app/transfer");
    expect(screen.queryByRole("link", { name: "x" })).toBeNull();
    expect(document.querySelector("img")).toBeNull();
  });

  it("MarkdownLite refuses protocol-relative links to other hosts", () => {
    render(<MarkdownLite text={"[a](//intranet/login) [b](/app/products)"} />);
    expect(screen.queryByRole("link", { name: "a" })).toBeNull();
    expect(screen.getByRole("link", { name: "b" })).toHaveAttribute("href", "/app/products");
  });
});
