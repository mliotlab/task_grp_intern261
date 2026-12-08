import { authApi } from "./auth";
import { api, auth } from "./client";
import { collectionsApi, type DocumentItem } from "./collections";
import { DEMO_USER, mockTokenFor } from "../mocks/handlers";

it("returns a document to its owner and hides it from another account", async () => {
  auth.token = mockTokenFor(DEMO_USER.email);
  const collection = await collectionsApi.create({ name: "Private" });
  const document = await collectionsApi.upload(collection.id,
    new File(["private PDF"], "private.pdf", { type: "application/pdf" }));
  const path = `/v1/documents/${document.id}`;
  expect((await api<DocumentItem>(path)).filename).toBe("private.pdf");
  const credentials = { email: "other-user@example.com", password: "password123" };
  await authApi.register(credentials);
  auth.token = (await authApi.login(credentials)).access_token;
  await expect(api(path)).rejects.toMatchObject({ status: 404, message: "Document not found" });
});
