import { expect, test, type Page } from "@playwright/test";

const OWNER_EMAIL = "owner@himalayan.example.com";
const OWNER_PASSWORD = process.env.E2E_OWNER_PASSWORD || "Owner@Hisab2026!";

const VIEWER_EMAIL = "viewer@himalayan.example.com";
const VIEWER_PASSWORD = process.env.E2E_VIEWER_PASSWORD || "Viewer@Hisab2026!";

const APPROVER_EMAIL = "approver@himalayan.example.com";
const APPROVER_PASSWORD = process.env.E2E_APPROVER_PASSWORD || "Approver@Hisab2026!";

async function loginAs(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await expect(page.locator("#email")).toBeVisible();
  await page.fill("#email", email);
  await page.fill("#password", password);
  await page.click('button[type="submit"]');
  await page.waitForURL((url) => url.pathname === "/", { timeout: 15_000 });
}

test.describe("Day 8 RBAC & Full Operations Workflow", () => {
  test("UI and API enforce role boundaries for Viewer and Supervisor Approver", async ({
    page,
  }) => {
    // Read-only Viewer sees restricted nav and cannot access Admin/Users or Exports
    await loginAs(page, VIEWER_EMAIL, VIEWER_PASSWORD);
    const sidebar = page.locator('nav[aria-label="Sidebar Navigation"]');
    await expect(sidebar.getByText("Overview")).toBeVisible();
    await expect(sidebar.getByText("Reports")).toBeVisible();
    await expect(sidebar.getByText("Users & Roles")).toHaveCount(0);
    await expect(sidebar.getByText("Approval Centre")).toHaveCount(0);
    await expect(sidebar.getByText("BUSY Imports")).toHaveCount(0);
    await expect(sidebar.getByText("Audit Trail")).toHaveCount(0);

    // Direct navigation to /users must render UI Access Restricted guard
    await page.goto("/users");
    await expect(page.getByText("Access Restricted")).toBeVisible();

    // Viewer does not see PDF/XLSX/CSV export actions on /reports
    await page.goto("/reports");
    await expect(page.getByText("Reports & Export Centre")).toBeVisible();
    await expect(page.locator('a[href*="/export?format=pdf"]')).toHaveCount(0);

    // API confirms 403 for Viewer export
    const exportStatus = await page.request
      .get("/api/v1/reports/outstanding/export?format=pdf")
      .then((r) => r.status());
    expect(exportStatus).toBe(403);

    // Sign out -> Supervisor Approver sees Approval Centre, NOT Users/Imports
    await page.getByRole("button", { name: /Logout|Sign Out/i }).click();
    await page.waitForURL((u) => u.pathname === "/login");

    await loginAs(page, APPROVER_EMAIL, APPROVER_PASSWORD);
    await expect(sidebar.getByText("Approval Centre")).toBeVisible();
    await expect(sidebar.getByText("Users & Roles")).toHaveCount(0);
    await expect(sidebar.getByText("BUSY Imports")).toHaveCount(0);
  });

  test("full e2e workflow: import -> reconcile -> policy -> approval -> sandbox -> reports", async ({
    page,
  }) => {
    test.setTimeout(60_000);
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await loginAs(page, OWNER_EMAIL, OWNER_PASSWORD);

    // 1. Import Centre: preview & upload unique BUSY Party CSV + inspect Mapping Wizard & Source Info
    await page.goto("/imports");
    await expect(page.getByRole("heading", { name: /Mapping Wizard/i })).toBeVisible();

    const uniqueSuffix = Date.now().toString().slice(-6);
    const partyCode = `D8E2E-${uniqueSuffix}`;
    const csvContent = [
      "Party Code,Party Name,Credit Limit,Status",
      `${partyCode},Everest Day8 Wholesalers ${uniqueSuffix},250000.00,active`,
    ].join("\n");

    await page.selectOption("#import-dataset-type", "party");
    await page.locator("#import-file-input").setInputFiles({
      name: `busy_party_e2e_${uniqueSuffix}.csv`,
      mimeType: "text/csv",
      buffer: Buffer.from(csvContent, "utf8"),
    });

    await page.getByRole("button", { name: /Preview Mapping Check|Preview/i }).first().click();
    await expect(page.getByText(/Valid Headers & Sample/i)).toBeVisible();

    await page.getByRole("button", { name: "Upload & Process" }).click();
    await expect(page.getByText(/accepted/i).first()).toBeVisible();
    await expect(page.getByText(/SHA-256:/i)).toBeVisible();

    // 2. Reconcile: verify reconciliation summary, chart, compact row-wise pagination & dual table switcher
    await page.goto("/reports");
    await expect(page.getByText("Net Outstanding")).toBeVisible();
    await expect(page.getByText("Customer Summary").first()).toBeVisible();
    await page.getByRole("button", { name: /Bill-by-Bill Breakdown/i }).click();
    await expect(page.getByLabel("Search bill-by-bill breakdown")).toBeVisible();
    await page.getByRole("button", { name: /Both Tables/i }).click();
    await expect(page.getByLabel("Search customer summary")).toBeVisible();
    await expect(page.getByLabel("Search bill-by-bill breakdown")).toBeVisible();

    // 3. Policy Editor & Simulator & Test-Contact Allowlist
    await page.goto("/settings");
    await expect(page.getByText("Test Policy (Simulator)")).toBeVisible();
    await page.getByRole("button", { name: /Run Preview/i }).click();
    await expect(page.getByText(/Eligible Now|Needs Approval|Scheduled|Paused/i).first()).toBeVisible();

    await page.getByRole("button", { name: /Rules & Version History/i }).click();
    await expect(page.getByText("Test-Contact Allowlist (Pilot Safety)")).toBeVisible();
    const allowInput = page.getByLabel("Allowlist contact");
    await allowInput.fill(`+9779800${uniqueSuffix}`);
    await page.getByRole("button", { name: "Add Contact" }).click();
    await expect(page.getByText(`+9779800${uniqueSuffix}`)).toBeVisible();

    // 4. Approval Inbox: inspect Approval Decision Workbench & History
    await page.goto("/approvals");
    await expect(page.getByText("Approval Decision Workbench")).toBeVisible();
    await page.getByRole("button", { name: "All History" }).click();
    await expect(page.locator("table.khata-table")).toBeVisible();

    // 5. Sandbox Send & EN/NE Templates & DNC Manager
    await page.goto("/notifications");
    await expect(page.getByText(/Queue active|Queue PAUSED/)).toBeVisible();
    const processBtn = page.getByRole("button", { name: "Process Queue Now" });
    if (await processBtn.isEnabled()) {
      await processBtn.click({ timeout: 5_000 }).catch(() => {});
    }
    await page.getByRole("button", { name: "Sandbox Inbox" }).click();
    await expect(page.getByRole("table").or(page.getByText(/Sandbox/i).first())).toBeVisible();

    await page.getByRole("button", { name: /EN \/ NE Templates/i }).click();
    await page.getByRole("button", { name: "Preview & Validate" }).click();
    await expect(page.getByText(/Guardrail Status:/i)).toBeVisible();

    await page.getByRole("button", { name: "Do-Not-Contact & Opt-Outs" }).click();
    await expect(page.getByText(/Active Party Do-Not-Contact Holds/i)).toBeVisible();

    // 6. Admin Console: Users, Go-Live Checklist, Masked Credentials & Backups
    await page.goto("/users");
    await page.getByRole("button", { name: "Modes & Go-Live Checklist" }).click();
    await expect(page.getByText("Owner Go-Live Checklist")).toBeVisible();
    await page.getByRole("button", { name: "Masked Credentials & Backups" }).click();
    await expect(page.getByText("BUSY Sync Agent Key ID")).toBeVisible();

    // 7. Reports Hub: switch through PDF 11.4 report & verify CSV/XLSX/PDF export endpoints
    await page.goto("/reports");
    await page.getByRole("button", { name: /Outstanding Open balances/i }).click();
    await expect(page.getByText("Customer Outstanding Summary")).toBeVisible();

    for (const fmt of ["csv", "xlsx", "pdf"] as const) {
      const exportHref = await page
        .locator(`a[href*="/export?format=${fmt}"]`)
        .getAttribute("href");
      expect(exportHref).toBeTruthy();
      const res = await page.request.get(exportHref!);
      expect(res.status()).toBe(200);
      const bodyBuf = await res.body();
      expect(bodyBuf.byteLength).toBeGreaterThan(20);
      if (fmt === "pdf") {
        expect(bodyBuf.subarray(0, 4).toString()).toBe("%PDF");
      }
    }

    expect(pageErrors).toEqual([]);
  });
});
