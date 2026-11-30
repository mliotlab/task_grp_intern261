import { expect, test } from "@playwright/test";

test("home page loads and asks a signed-out user to sign in", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("Enterprise Research Agent");
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});

// TODO(Sprint 3): the golden path —
// register → sign in → create collection → upload a PDF → wait until "ready" →
// ask a question → wait for "succeeded" → report contains a citation → clicking it shows the source.
test.skip("golden path: upload, research, open citation", async () => {});
