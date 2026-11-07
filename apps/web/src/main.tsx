import "@aurora/ui/src/tokens.css";
import { ToastProvider } from "@aurora/ui";
import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { router } from "./router";
import { AnalyticsProvider, queryClient } from "./lib/session";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AnalyticsProvider>
          <RouterProvider router={router} />
        </AnalyticsProvider>
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
);
