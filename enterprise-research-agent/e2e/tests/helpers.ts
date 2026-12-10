import { randomUUID } from "node:crypto";
import { expect, test, type Page, type TestInfo } from "@playwright/test";

export const POLICY_FILENAME = "account-policy.pdf";

/** Small, valid, text-based PDF; no personal data or external fixture download. */
export function policyPdf(): Buffer {
  const lines = [
    "Privileged Account Policy",
    "Privileged accounts must use multifactor authentication.",
    "Access must be limited to the least privilege required for assigned work.",
    "Account managers must review privileged access every quarter.",
    "Only approved administrators may access production systems.",
  ];
  const stream = ["BT /F1 12 Tf 50 760 Td", ...lines.flatMap((line, i) => [
    ...(i > 0 ? ["0 -24 Td"] : []), `(${line}) Tj`,
  ]), "ET"].join("\n");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}\nendstream`,
  ];
  let pdf = "%PDF-1.4\n";
  const offsets = [0];
  for (const [index, object] of objects.entries()) {
    offsets.push(Buffer.byteLength(pdf));
    pdf += `${index + 1} 0 obj\n${object}\nendobj\n`;
  }
  const xref = Buffer.byteLength(pdf);
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  pdf += offsets.slice(1).map((offset) => `${String(offset).padStart(10, "0")} 00000 n \n`).join("");
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(pdf);
}

export async function researchThroughUI(page: Page, testInfo: TestInfo) {
  const id = randomUUID();
  const email = `era-e2e-${id}@example.com`;
  const password = "EraE2E-password-2026";
  const collection = `E2E policies ${id.slice(0, 8)}`;
  let collectionId = "";

  await test.step("register, sign out and sign in through the UI", async () => {
    await page.goto("/");
    await page.getByRole("tab", { name: "Create account", exact: true }).click();
    await page.getByLabel("Email", { exact: true }).fill(email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Create account", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Collections", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
    await page.getByLabel("Email", { exact: true }).fill(email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Collections", exact: true })).toBeVisible();
  });

  await test.step("create a collection and reject an unsupported file", async () => {
    await page.getByRole("button", { name: "New collection", exact: true }).click();
    await page.getByLabel("Name", { exact: true }).fill(collection);
    await page.getByRole("button", { name: "Create collection", exact: true }).click();
    await expect(page.getByRole("heading", { name: collection, exact: true })).toBeVisible();
    await page.getByLabel("Upload documents").setInputFiles({
      name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("not a PDF"),
    });
    await expect(page.getByRole("alert")).toContainText("only PDF files are supported");
  });

  await test.step("upload a PDF and wait for ingestion", async () => {
    await page.getByLabel("Upload documents").setInputFiles({
      name: POLICY_FILENAME, mimeType: "application/pdf", buffer: policyPdf(),
    });
    const row = page.getByRole("row").filter({ hasText: POLICY_FILENAME });
    await expect(row).toBeVisible();
    const terminal = row.getByText(/^(Ready|Failed)$/);
    await expect(terminal).toBeVisible({ timeout: 180_000 });
    await expect(terminal, "Ingestion must succeed, not just reach a terminal state").toHaveText("Ready");
    await expect(page.getByRole("alert")).toHaveCount(0);
  });

  await test.step("submit research and read a cited report", async () => {
    await page.getByRole("link", { name: "Research", exact: true }).click();
    await expect(page.getByLabel("Collection", { exact: true })).toContainText(collection);
    const collectionOption = page.getByRole("option").filter({ hasText: collection });
    collectionId = await collectionOption.getAttribute("value") ?? "";
    await page.getByLabel("Collection", { exact: true }).selectOption(collectionId);
    await page.getByLabel("Research question").fill("What controls are required for privileged accounts?");
    await page.getByRole("button", { name: "Start research", exact: true }).click();
    await expect(page).toHaveURL(/\/research\/[^/]+$/);
    // Queued/running can finish between polls; the terminal state and report must be observed.
    const terminal = page.getByText(/^(Completed|Failed|Cancelled)$/);
    await expect(terminal).toBeVisible({ timeout: 210_000 });
    await expect(terminal, "Research must succeed, not just reach a terminal state").toHaveText("Completed");
    const report = page.getByRole("article", { name: "Report" });
    await expect(report.getByRole("heading", { name: /^(Summary|Tóm tắt)$/ })).toBeVisible();
    await expect(report.getByRole("heading", { name: /^(Findings|Các phát hiện)$/ })).toBeVisible();
    await expect(report.getByRole("heading", { name: /^(Conclusion|Kết luận)$/ })).toBeVisible();
    await expect(report.getByRole("button", { name: /^Source \d+:/ }).first()).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
    await testInfo.attach("cited-report", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
  });
  return { collectionId, collectionName: collection, jobPath: new URL(page.url()).pathname };
}

export async function signInAsAnotherUser(page: Page) {
  const email = `era-other-${randomUUID()}@example.com`;
  const password = "EraE2E-password-2026";
  await page.getByRole("link", { name: "Collections", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Collections", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("tab", { name: "Create account", exact: true }).click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Collections", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Collections", exact: true })).toBeVisible();
}

export async function openFirstCitation(page: Page) {
  const report = page.getByRole("article", { name: "Report" });
  const [response] = await Promise.all([
    page.waitForResponse((response) => response.request().method() === "GET" &&
      /\/v1\/chunks\/[^/?]+$/.test(new URL(response.url()).pathname)),
    report.getByRole("button", { name: /^Source \d+:/ }).first().click(),
  ]);
  const sources = page.getByRole("complementary", { name: "Sources" });
  await expect(sources.getByRole("heading", { name: POLICY_FILENAME, exact: true })).toBeVisible();
  return { response, sources };
}
