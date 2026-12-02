import { expect, test } from "@playwright/test";
import { openFirstCitation, POLICY_FILENAME, researchThroughUI } from "./helpers";

test("home page loads and asks a signed-out user to sign in", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("Enterprise Research Agent");
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});

test("a signed-out research deep link redirects to sign in", async ({ page }) => {
  await page.goto("/research/00000000-0000-4000-8000-999999999999");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});

test("golden path: register, upload, research and read the cited source (FR-06)", async ({ page }, testInfo) => {
  await researchThroughUI(page, testInfo);
  const { response, sources } = await openFirstCitation(page);
  expect(response.status(), "The cited source passage must be accessible").toBe(200);
  const source = await response.json() as { id: string; filename: string; text: string; page: number | null };
  expect(source.id).toBe(new URL(response.url()).pathname.split("/").at(-1));
  expect(source.filename).toBe(POLICY_FILENAME);
  expect(source.text.trim().length).toBeGreaterThan(0);
  await expect(sources.locator("blockquote")).toHaveText(source.text);
  await expect(sources.getByRole("alert")).toHaveCount(0);
  if (source.page != null) await expect(sources).toContainText(`Page ${source.page}`);
  await testInfo.attach("source-preview", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
  await sources.getByRole("button", { name: "Close source" }).click();
  await expect(sources).toContainText("Select a numbered citation");
});
