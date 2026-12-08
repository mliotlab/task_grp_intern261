import { expect, test } from "@playwright/test";
import { openFirstCitation, POLICY_FILENAME, researchThroughUI, signInAsAnotherUser } from "./helpers";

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
  const owned = await researchThroughUI(page, testInfo);
  const { response, sources } = await openFirstCitation(page);
  expect(response.status(), "The cited source passage must be accessible").toBe(200);
  const source = await response.json() as { id: string; document_id: string; filename: string; text: string; page: number | null };
  expect(source.id).toBe(new URL(response.url()).pathname.split("/").at(-1));
  expect(source.filename).toBe(POLICY_FILENAME);
  expect(source.text.trim().length).toBeGreaterThan(0);
  await expect(sources.locator("blockquote")).toHaveText(source.text);
  await expect(sources.getByRole("alert")).toHaveCount(0);
  if (source.page != null) await expect(sources).toContainText(`Page ${source.page}`);
  await testInfo.attach("source-preview", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
  await sources.getByRole("button", { name: "Close source" }).click();
  await expect(sources).toContainText("Select a numbered citation");

  await test.step("sign in as user B and reject access to user A's data (FR-07)", async () => {
    await signInAsAnotherUser(page);
    await expect(page.getByText(owned.collectionName, { exact: true })).toHaveCount(0);
    // Keep SPA state (and the local MSW database) while opening an unauthorized route.
    const openRoute = async (path: string) => page.evaluate((next) => {
      history.pushState({}, "", next);
      dispatchEvent(new PopStateEvent("popstate"));
    }, path);
    await openRoute(`/collections/${owned.collectionId}`);
    await expect(page.getByText("Collection not found", { exact: true })).toBeVisible();
    await openRoute(owned.jobPath);
    await expect(page.getByRole("heading", { name: "Report not found", exact: true })).toBeVisible();
    await expect(page.getByRole("article", { name: "Report" })).toHaveCount(0);
    expect(await page.evaluate(() => Boolean(localStorage.getItem("era.token")))).toBe(true);
    const origin = new URL(response.url()).origin;
    const privateJob = owned.jobPath.replace("/research/", "/v1/research/");
    const attempts = [
      { method: "GET", path: privateJob },
      { method: "GET", path: `/v1/collections/${owned.collectionId}/documents` },
      { method: "GET", path: `/v1/documents/${source.document_id}` },
      { method: "GET", path: `/v1/chunks/${source.id}` },
    ];
    for (const { method, path } of attempts) {
      const denied = await page.evaluate(async ({ url, method }) => {
        const result = await fetch(url, { method, headers: { Authorization: `Bearer ${localStorage.getItem("era.token")}` } });
        return { status: result.status, body: await result.text() };
      }, { url: `${origin}${path}`, method });
      expect(denied.status, `${path} must hide another user's resource`).toBe(404);
      const body = denied.body;
      expect(body).not.toContain(POLICY_FILENAME);
      expect(body).not.toContain(source.text);
    }
    await testInfo.attach("other-account-denied", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
  });
});

test("invalid credentials keep the user signed out", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill("invalid-credentials@example.com");
  await page.getByLabel("Password", { exact: true }).fill("incorrect-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
});
