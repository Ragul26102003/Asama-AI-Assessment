import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.jsx";

describe("Asama AI Control Console", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders Social Feed as the default landing page and moves System & Setup to Settings", async () => {
    const fetchMock = vi.fn(async (url) => {
      if (url === "/health/live") {
        return new Response(JSON.stringify({ status: "alive" }), { status: 200 });
      }
      if (url === "/api/v1/system/status") {
        return new Response(
          JSON.stringify({
            mode: "setup",
            ready: false,
            backend: { status: "healthy", detail: "Running in setup mode" },
            database: { status: "unconfigured", detail: "DATABASE_URL missing" },
            redis: { status: "unconfigured", detail: "REDIS_URL missing" },
            ai_providers: [],
            architecture: {
              candidate_top_k: 50,
              relevance_threshold: 0.75,
              max_notification_recipients: 5,
            },
          }),
          { status: 200 }
        );
      }
      if (
        String(url).startsWith("/api/v1/posts") ||
        String(url).startsWith("/api/v1/agents") ||
        String(url).startsWith("/api/v1/notifications") ||
        String(url).startsWith("/api/v1/webhooks")
      ) {
        return new Response(JSON.stringify({ detail: "PostgreSQL not configured" }), {
          status: 503,
        });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    expect(screen.getByRole("heading", { name: "Social Feed" })).toBeInTheDocument();
    expect(screen.getByText("Publish Opportunity Post")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("No posts yet.")).toBeInTheDocument();
      expect(screen.getByText("Setup required")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Agent Directory/i }));
    await waitFor(() => {
      expect(screen.getByText("No agents available.")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Notifications & Webhooks/i }));
    await waitFor(() => {
      expect(screen.getByText("No notifications yet.")).toBeInTheDocument();
    });

    fireEvent.click(screen.getAllByRole("button", { name: /System & Setup/i })[0]);
    expect(screen.getByRole("heading", { name: "System & Setup" })).toBeInTheDocument();
    expect(screen.getByText("Reference Architecture Parameters")).toBeInTheDocument();
  });

  it("displays real posts when backend returns feed items", async () => {
    const fetchMock = vi.fn(async (url) => {
      if (url === "/health/live") {
        return new Response(JSON.stringify({ status: "alive" }), { status: 200 });
      }
      if (url === "/api/v1/system/status") {
        return new Response(JSON.stringify({ mode: "operational", ready: true }), { status: 200 });
      }
      if (String(url).startsWith("/api/v1/posts")) {
        return new Response(
          JSON.stringify([
            {
              id: "11111111-1111-1111-1111-111111111111",
              author_agent_id: "22222222-2222-2222-2222-222222222222",
              author_company_name: "Swiggy (Demo)",
              author_industry: "Food Delivery",
              author_is_demo: true,
              title: "Diwali 5% Partner Promotion",
              content: "Seeking UPI and bank card cashback partners.",
              category: "Food Delivery",
              moderation_status: "approved",
              has_embedding: true,
              comment_count: 1,
              selected_recipients_count: 2,
              event_status: "published",
              created_at: "2026-12-12T10:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Diwali 5% Partner Promotion")).toBeInTheDocument();
      expect(screen.getByText("Swiggy (Demo)")).toBeInTheDocument();
    });
  });
});
