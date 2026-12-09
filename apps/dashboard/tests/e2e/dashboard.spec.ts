import { expect, test, type Page } from "@playwright/test";

const OWNER_EMAIL = "owner@himalayan.example.com";
const OWNER_PASSWORD = process.env.E2E_OWNER_PASSWORD || "Owner@Hisab2026!";

async function signInAsOwner(page: Page): Promise<void> {
  await page.goto("/login");
  await expect(page.locator("#email")).toBeVisible();
  await page.fill("#email", OWNER_EMAIL);
  await page.fill("#password", OWNER_PASSWORD);
  await page.click('button[type="submit"]');
  await page.waitForURL((url) => url.pathname === "/", { timeout: 15_000 });
}

test.describe("Day 7 Owner Dashboard & Drill-downs", () => {
  test("login, load owner dashboard KPIs/charts, filter invoices, and drill into party dossier", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. Login -> Owner Dashboard
    await signInAsOwner(page);
    await expect(page.getByText("Total Outstanding")).toBeVisible();
    await expect(page.getByText("Overdue Total")).toBeVisible();
    await expect(page.getByText("Control & Attention")).toBeVisible();
    await expect(page.getByText(/Highest Outstanding Parties|Top Debtor/i)).toBeVisible();
    await expect(page.getByText(/Reminder Status Funnel/i)).toBeVisible();

    // Verify upcoming window filter updates cleanly
    const windowSelect = page.getByLabel(/Upcoming due window/i);
    await expect(windowSelect).toBeVisible();
    await windowSelect.selectOption("14");
    await expect(page.getByText("Due Today / Next 14d")).toBeVisible();

    // 2. Navigate to Invoices list & verify server-side filter, sort & export link
    await page.goto("/invoices");
    await expect(page.locator("table.khata-table")).toBeVisible();
    await expect(page.locator("table.khata-table tbody tr").first()).toBeVisible();

    const exportLink = page.locator('a[href*="/api/v1/invoices/export"]');
    await expect(exportLink).toBeVisible();

    // Filter by aging bucket
    const bucketSelect = page.locator("select").nth(1);
    await bucketSelect.selectOption("60+");
    await expect(page.locator("table.khata-table tbody")).toBeVisible();

    // Reset filter and test sorting by Outstanding
    await bucketSelect.selectOption("");
    await page.getByRole("button", { name: /Outstanding/i }).click();
    await expect(page.locator("table.khata-table tbody tr").first()).toBeVisible();

    // 3. Navigate to Parties & drill down into 5-tab Customer 360 Dossier
    await page.goto("/parties");
    const firstPartyRow = page.locator("table.khata-table tbody tr.cursor-pointer").first();
    await expect(firstPartyRow).toBeVisible();
    await firstPartyRow.click();

    await expect(page.getByText("Total Billed")).toBeVisible();
    await expect(page.getByText("Net Outstanding")).toBeVisible();

    await page.getByRole("button", { name: /^Bills \(/ }).click();
    await page.getByRole("button", { name: /^Contacts \(/ }).click();
    await page.getByRole("button", { name: /^Reminders \(/ }).click();
    await page.getByRole("button", { name: /^Notes$/ }).click();
    await expect(page.getByRole("button", { name: /^Notes$/ })).toBeVisible();

    // 4. Drill-down directly from Owner Dashboard Top Debtors to /parties?party_id=
    await page.goto("/");
    const debtorLink = page.locator('a[href^="/parties?party_id="]').first();
    if ((await debtorLink.count()) > 0) {
      await debtorLink.click();
      await page.waitForURL((url) => url.pathname === "/parties" && url.searchParams.has("party_id"));
      await expect(page.getByText("Total Billed")).toBeVisible();
    }

    expect(pageErrors).toEqual([]);
  });
});
