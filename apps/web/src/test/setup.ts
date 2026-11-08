import "@testing-library/jest-dom/vitest";

// jsdom lacks layout APIs the chat panel uses.
Element.prototype.scrollTo = function scrollTo() {};
Element.prototype.scrollIntoView = function scrollIntoView() {};

// The API client captures `fetch` when its module loads, so install a delegating fetch before any
// app module is imported; each test sets the handler (src/test/harness.tsx). No real network.
type Handler = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
let handler: Handler | null = null;
(globalThis as { __setFetchHandler?: (h: Handler | null) => void }).__setFetchHandler = (h) => {
  handler = h;
};
globalThis.fetch = (input: RequestInfo | URL, init?: RequestInit) =>
  handler ? handler(input, init) : Promise.reject(new Error(`unexpected fetch ${String(input)}`));
