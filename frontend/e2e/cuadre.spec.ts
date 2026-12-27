import { expect, test } from "@playwright/test";

test.describe("Cuadre demo workspace E2E", () => {
  test("explores seeded demo workspace end-to-end with zero errors", async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await page.goto("/");

    // Landing auth screen
    await expect(page.getByText("Explore Demo Workspace")).toBeVisible();
    await page.getByRole("button", { name: /Explore Demo Workspace/i }).click();

    // Overview dashboard
    await expect(page.getByRole("heading", { name: "Reconciliation Overview" })).toBeVisible();
    await expect(page.getByText("Match Rate")).toBeVisible();
    await expect(page.getByText("Exact Match")).toBeVisible();
    await expect(page.getByText("Recent Reconciliation Runs")).toBeVisible();

    // Verify Close Pack .xlsx download succeeds
    const closePackHref = await page
      .getByRole("link", { name: /Close Pack/i })
      .getAttribute("href");
    expect(closePackHref).toBeTruthy();
    const dlResp = await page.request.get(closePackHref!);
    expect(dlResp.status()).toBe(200);
    expect(dlResp.headers()["content-type"]).toContain("spreadsheetml.sheet");

    // Review Queue split-pane
    await page.getByRole("button", { name: "Review Queue" }).click();
    await expect(page.getByRole("heading", { name: "Match Review Queue" })).toBeVisible();
    await expect(page.getByText("Expected (Left")).toBeVisible();
    await expect(page.getByText("Settled (Right")).toBeVisible();

    // Ledger Explorer & pagination
    await page.getByRole("button", { name: "Ledger" }).click();
    await expect(page.getByRole("heading", { name: "Ledger Explorer" })).toBeVisible();
    await expect(page.getByText(/entries · page 1 of/i)).toBeVisible();

    // Imports view
    await page.getByRole("button", { name: "Imports" }).click();
    await expect(page.getByRole("heading", { name: /Import Statements/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /Sample Dirty Invoices/i })).toBeVisible();

    // PDF Extractor disabled banner (no GEMINI_API_KEY in CI)
    await page.getByRole("button", { name: "PDF Extractor" }).click();
    await expect(page.getByText("Disabled in this environment")).toBeVisible();

    // Immutable Audit Log
    await page.getByRole("button", { name: "Audit Log" }).click();
    await expect(page.getByRole("heading", { name: "Immutable Audit Log" })).toBeVisible();
    await expect(page.getByText("RUN_COMPLETED")).toBeVisible();

    // Only ignore browser-logged 401 from initial unauthenticated /auth/me check.
    const unexpected = consoleErrors.filter((e) => !e.includes("401"));
    expect(unexpected).toEqual([]);
  });
});
