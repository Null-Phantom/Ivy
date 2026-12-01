import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Button, EmptyState, ErrorState, LoadingState, StatusBadge, cn } from "./index.js";

describe("@ivy/ui", () => {
  it("merges Tailwind classes cleanly", () => {
    expect(cn("px-2 py-1", "px-4")).toBe("py-1 px-4");
  });

  it("renders Button, StatusBadge, and state views accessibly", () => {
    render(
      <div>
        <Button>Confirm</Button>
        <StatusBadge tone="good">Granted</StatusBadge>
        <LoadingState title="Loading runtime" />
        <EmptyState title="Nothing here" />
        <ErrorState title="Connection failed" />
      </div>,
    );

    expect(screen.getByRole("button", { name: "Confirm" })).toBeInTheDocument();
    expect(screen.getByText("Granted")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading runtime");
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Connection failed");
  });
});
