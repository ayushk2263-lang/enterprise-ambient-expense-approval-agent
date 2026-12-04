import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Testing Library only auto-cleans when its globals are enabled; they are not,
// so unmount every tree explicitly between tests.
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
