import { test, expect, type Page } from "@playwright/test";

// Financial Reports (/reports): the books' own reports. Checks that hold for any company with some
// data: every report opens with its one-line summary, every column explains itself, and the
// interactive parts (sort, search, totals, drill-downs) work. Run with
// `npx playwright test financial-reports` (from e2e/) while the dev app is up.
//
// The backend allows 10 logins/refreshes a minute per IP, and every full page load spends a refresh.
// So the file signs in once and moves around with the app's own router instead of page.goto.

const EMAIL = process.env.ADMIN_EMAIL ?? "admin@example.com";
const PASSWORD = process.env.ADMIN_PASSWORD ?? "ChangeMe!123";

test.describe.configure({ mode: "serial" });
let page: Page;

test.beforeAll(async ({ browser, baseURL }) => {
  page = await browser.newPage({ baseURL, viewport: { width: 1600, height: 1000 } });
  await page.goto("/login");
  await page.fill("#email", EMAIL);
  await page.fill("#password", PASSWORD);
  await page.click('button[type="submit"]');
  await page.waitForURL((url) => !url.pathname.startsWith("/login"));
});
test.afterAll(async () => {
  await page.close();
});

// Client-side navigation: no reload, so no token refresh.
async function visit(p: Page, path: string) {
  await p.evaluate(async (to) => {
    const app = (document.querySelector("#app") as unknown as { __vue_app__: { config: { globalProperties: { $router: { push(t: string): Promise<unknown> } } } } }).__vue_app__;
    await app.config.globalProperties.$router.push(to);
  }, path);
}

const nav = (page: Page) => page.getByRole("navigation", { name: "Financial reports" });
const errorBanner = (page: Page) => page.locator("p.bg-red-50");
const settled = async (page: Page) => {
  await expect(page.locator("[aria-busy=true]")).toHaveCount(0, { timeout: 20_000 });
  await expect(page.locator(".pointer-events-none.opacity-60")).toHaveCount(0, { timeout: 20_000 });
};

async function open(page: Page, title: string) {
  await nav(page).getByRole("button", { name: title, exact: true }).click();
  await expect(page.getByRole("heading", { level: 2, name: title })).toBeVisible();
  await settled(page);
}

test("every report opens with a summary, and every column has an info icon", async () => {
  await visit(page, "/reports");
  await expect(nav(page)).toBeVisible();
  await settled(page);
  const buttons = nav(page).getByRole("button");
  const count = await buttons.count();
  expect(count).toBe(19);

  const failures: string[] = [];
  for (let i = 0; i < count; i++) {
    const title = (await buttons.nth(i).innerText()).trim();
    await open(page, title);
    if (!(await page.getByTestId("report-summary").innerText()).trim()) failures.push(`${title}: no summary`);
    if ((await errorBanner(page).count()) > 0) failures.push(`${title}: ${await errorBanner(page).innerText()}`);
    const heads = await page.locator("thead th").count();
    const tips = await page.locator("thead th [data-testid=info-tip]").count();
    if (heads !== tips) failures.push(`${title}: ${tips} info icons for ${heads} columns`);
  }
  expect(failures, failures.join("\n")).toEqual([]);
});

test("old ?tab= deep links still land on the right report", async () => {
  await visit(page, "/reports?tab=share-balance");
  await expect(page.getByRole("heading", { level: 2, name: "Cap Table" })).toBeVisible();
  await visit(page, "/reports?tab=bank-recon");
  await expect(page.getByRole("heading", { level: 2, name: "Uncleared Items" })).toBeVisible();
});

test("the menu search narrows the list by title or summary", async () => {
  await visit(page, "/reports");
  await page.getByLabel("Find a report").fill("overdue");
  await expect(nav(page).getByRole("button", { name: "Receivables Summary" })).toBeVisible();
  await expect(nav(page).getByRole("button", { name: "Trial Balance" })).toHaveCount(0);
  await page.getByLabel("Find a report").fill("");
});

test("a column's info icon explains it", async () => {
  await visit(page, "/reports?tab=ar-summary");
  await settled(page);
  await page.locator("thead th", { hasText: "90+" }).getByTestId("info-tip").hover();
  await expect(page.getByTestId("info-tip-text")).toContainText("more than 90 days past due");
});

test("sorting, searching and the live totals row", async () => {
  await visit(page, "/reports?tab=sales-register");
  await page.getByRole("button", { name: "This FY" }).click();
  await settled(page);
  const rows = page.locator("tbody tr");
  test.skip((await rows.count()) < 2, "needs at least two sales invoices this year");

  await page.locator("thead th", { hasText: "Grand total" }).getByRole("button", { name: "Grand total", exact: true }).click();
  await expect(page.locator("thead th", { hasText: "Grand total" })).toHaveAttribute("aria-sort", "descending");
  const figures = await rows.evaluateAll((trs) =>
    trs.map((tr) => Number((tr.children[5] as HTMLElement).innerText.replace(/[^\d.-]/g, ""))),
  );
  expect(figures).toEqual([...figures].sort((a, b) => b - a));

  const firstCustomer = (await rows.first().locator("td").nth(2).innerText()).trim();
  await page.getByTestId("report-search").fill(firstCustomer);
  await expect(page.getByTestId("report-row-count")).toContainText(" of ");
  await expect(page.getByTestId("report-totals-row")).toContainText("shown rows");
});

test("Receivables Summary drills into that customer's unpaid invoices", async () => {
  await visit(page, "/reports?tab=ar-summary");
  await settled(page);
  const first = page.locator("tbody tr").first();
  test.skip((await first.locator("td").count()) < 2, "nothing outstanding");
  const customer = (await first.locator("td").first().innerText()).trim();
  await first.click();
  await expect(page.getByRole("heading", { level: 2, name: "Receivables Ageing" })).toBeVisible();
  await settled(page);
  await expect(page.getByTestId("report-search")).toHaveValue(customer);
  for (const cell of await page.locator("tbody tr td:first-child").allInnerTexts()) expect(cell.trim()).toBe(customer);
});

test("Trial Balance is balanced, folds groups and opens an account's ledger", async () => {
  await visit(page, "/reports?tab=trial-balance");
  await settled(page);
  await expect(page.getByText(/Balanced — closing debits equal closing credits/)).toBeVisible();

  const before = await page.locator("tbody tr").count();
  await page.getByRole("button", { name: "Top level only" }).click();
  expect(await page.locator("tbody tr").count()).toBeLessThan(before);
  await page.getByRole("button", { name: "Expand all" }).click();

  const leaf = page.locator("tbody tr:not(.font-semibold)").first();
  const account = (await leaf.locator("td").first().innerText()).trim();
  await leaf.click();
  await expect(page.getByRole("heading", { level: 2, name: "General Ledger" })).toBeVisible();
  await expect(page.getByText(`Account: ${account}`)).toBeVisible();
  await expect(page).toHaveURL(/account=/);
});
