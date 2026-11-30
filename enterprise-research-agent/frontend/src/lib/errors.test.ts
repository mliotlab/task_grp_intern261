import { userFacingError } from "./errors";

describe("userFacingError", () => {
  it.each([
    ["ValueError: No extractable text found in the document.", "No extractable text found in the document."],
    ["pymupdf.FileDataError: Failed to open file.", "Failed to open file."],
    ["RuntimeException: Timed out", "Timed out"],
    ["Only PDF files are supported.", "Only PDF files are supported."],
    ["Error: ", "Error: "],
  ])("%s", (input, expected) => {
    expect(userFacingError(input)).toBe(expected);
  });
});
