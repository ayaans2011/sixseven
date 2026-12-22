import { estimateMultiFileGenerationCost } from "./AIWorkspace";
jest.mock("react-router-dom", () => ({ Link: "a" }));

describe("estimateMultiFileGenerationCost", () => {
  test("shows the base ₹5 cost for a simple prompt", () => {
    expect(estimateMultiFileGenerationCost("Create a simple portfolio website")).toEqual({ multiplier: 1, amount: 5 });
  });

  test("matches the backend 2x, 4x and 6x complexity tiers", () => {
    expect(estimateMultiFileGenerationCost("Create a multilingual website")).toEqual({ multiplier: 2, amount: 10 });
    expect(estimateMultiFileGenerationCost("Create a multilingual website with dashboard")).toEqual({ multiplier: 4, amount: 20 });
    expect(estimateMultiFileGenerationCost("Create a multilingual website with dashboard and backend database")).toEqual({ multiplier: 6, amount: 30 });
  });
});
