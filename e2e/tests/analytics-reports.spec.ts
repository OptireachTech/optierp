import { test, expect, type Page } from "@playwright/test";

// Business Reports (/analytics-reports): the generic runner that renders every registered
// analytics report. These checks hold for any company with some data; they do not depend on
// particular numbers. Run with `npm test -- analytics-reports` (from e2e/) while the dev app is up.

const EMAIL = process.env.ADMIN_EMAIL ?? "admin@example.com";
const PASSWORD = process.env.ADMIN_PASSWORD ?? "ChangeMe!123";

test.beforeEach(async ({ page }) => {
  await page.goto("/login");
  await page.fill("#email", EMAIL);
  await page.fill("#password", PASSWORD);
  await page.click('button[type="submit"]');
  await page.waitForURL((url) => !url.pathname.startsWith("/login"));
});

const nav = (page: Page) => page.locator("nav").filter({ hasText: "Not tracked yet" }).first();
const errorBanner = (page: Page) => page.locator("p.bg-red-50");

async function open(page: Page, title: string) {
  await nav(page).getByRole("button", { name: title, exact: true }).click();
  await expect(page.getByRole("heading", { level: 2, name: title })).toBeVisible();
  await expect(page.getByText("Running…")).toHaveCount(0);
}

test("the Accounting sidebar links to Business Reports", async ({ page }) => {
  await page.goto("/accounting");
  await page.getByRole("link", { name: "Business Reports" }).first().click();
  await expect(page).toHaveURL(/\/analytics-reports/);
  await expect(page.getByRole("heading", { level: 1, name: "Business Reports" })).toBeVisible();
});

test("the catalogue is grouped by category and opens the first report", async ({ page }) => {
  await page.goto("/analytics-reports");
  await expect(nav(page)).toBeVisible();
  for (const category of ["Cash & liquidity", "Sales & customers", "Purchasing & suppliers", "Inventory"]) {
    await expect(nav(page).getByText(category, { exact: true })).toBeVisible();
  }
  await expect(page).toHaveURL(/report=/); // the URL carries the selection
  await expect(errorBanner(page)).toHaveCount(0);
});

test("every report runs with its default parameters and shows a table or an empty message", async ({ page }) => {
  await page.goto("/analytics-reports");
  await expect(nav(page)).toBeVisible();
  const buttons = nav(page).locator("button");
  const count = await buttons.count();
  expect(count).toBeGreaterThanOrEqual(79); // 78 reports (Phases 1-4) + the not-tracked topics + the not-tracked topics

  const failures: string[] = [];
  for (let i = 0; i < count; i++) {
    const button = buttons.nth(i);
    const title = (await button.innerText()).trim();
    await button.click();
    await expect(page.getByRole("heading", { level: 2, name: title })).toBeVisible();
    await expect(page.getByText("Running…")).toHaveCount(0, { timeout: 20_000 });
    if ((await errorBanner(page).count()) > 0) {
      failures.push(`${title}: ${await errorBanner(page).innerText()}`);
    }
    // Every column heading carries an info icon that explains it.
    const heads = await page.locator("thead th").count();
    const tips = await page.locator("thead th [data-testid=info-tip]").count();
    if (heads !== tips) failures.push(`${title}: ${tips} info icons for ${heads} columns`);
  }
  expect(failures, failures.join("\n")).toEqual([]);
});

test("hovering a column's info icon explains the column", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Cash & Bank Position");
  const balance = page.locator("thead th", { hasText: "Balance" });
  await balance.getByTestId("info-tip").hover();
  const tip = page.getByTestId("info-tip-text");
  await expect(tip).toBeVisible();
  await expect(tip).toContainText("Debits minus credits");
  await expect(tip).toContainText("Balance"); // the column name is the bubble's title
  await page.mouse.move(5, 5);
  await expect(tip).toHaveCount(0);
});

test("a not-tracked topic explains instead of showing numbers", async ({ page }) => {
  await page.goto("/analytics-reports");
  await nav(page).getByRole("button", { name: "Lead funnel and win rate" }).click();
  await expect(page.getByText(/Not tracked: CRM leads/)).toBeVisible();
  await expect(page.locator("table")).toHaveCount(0);
});

test("changing a parameter and pressing Run re-runs the report", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Sales Trend");
  await expect(page.locator("th", { hasText: "3-month average" })).toBeVisible();
  await page.getByLabel("Moving average (months)").fill("2");
  await page.getByRole("button", { name: "Run" }).click();
  await expect(page.locator("th", { hasText: "2-month average" })).toBeVisible();
});

test("an invalid parameter shows the server's message rather than a blank screen", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Sales Trend");
  await page.getByLabel("Moving average (months)").fill("99");
  await page.getByRole("button", { name: "Run" }).click();
  await expect(errorBanner(page)).toContainText("window must be between 1 and 12");
});

test("Export CSV downloads the table that is on screen", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Cash & Bank Position");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export CSV" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe("cash-bank-position.csv");
  const stream = await file.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(chunk as Buffer);
  const header = Buffer.concat(chunks).toString("utf8").split("\n")[0];
  expect(header).toBe("Account,Type,Currency,Balance");
});

test("Export Excel downloads a real workbook of the report on screen", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Cash & Bank Position");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export Excel" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^cash-bank-position-\d{4}-\d\d-\d\d\.xlsx$/);
  const stream = await file.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(chunk as Buffer);
  const bytes = Buffer.concat(chunks);
  expect(bytes.subarray(0, 2).toString()).toBe("PK"); // an .xlsx file is a zip archive
  expect(bytes.length).toBeGreaterThan(2000);
});

test("Export PDF downloads a PDF, or says plainly that the PDF engine is missing", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Cash & Bank Position");
  const download = page.waitForEvent("download", { timeout: 10_000 }).catch(() => null);
  await page.getByRole("button", { name: "Export PDF" }).click();
  const file = await download;
  if (file) {
    expect(file.suggestedFilename()).toMatch(/\.pdf$/);
    const stream = await file.createReadStream();
    const chunks: Buffer[] = [];
    for await (const chunk of stream) chunks.push(chunk as Buffer);
    expect(Buffer.concat(chunks).subarray(0, 5).toString()).toBe("%PDF-");
  } else {
    await expect(errorBanner(page)).toContainText("PDF engine is not installed");
  }
});

test("the period a report covers is shown even when the date boxes are left blank", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Top Customers (Pareto / ABC)");
  await expect(page.getByTestId("report-period")).toContainText(/Showing: \d\d-\d\d-\d{4} to \d\d-\d\d-\d{4}/);
  await open(page, "Cash & Bank Position");
  await expect(page.getByTestId("report-period")).toContainText(/Showing: as on \d\d-\d\d-\d{4}/);
});

test("figures and the formula notes are shown together", async ({ page }) => {
  await page.goto("/analytics-reports");
  await open(page, "Top Customers (Pareto / ABC)");
  await expect(page.getByText("Total net sales")).toBeVisible();
  await expect(page.getByText(/HHI = sum of squared revenue shares/)).toBeVisible();
  await page.screenshot({ path: "out/analytics-top-customers.png", fullPage: true });
});
