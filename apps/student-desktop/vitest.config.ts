import { defineConfig } from 'vitest/config';

// Tests that need a DOM declare it themselves with a `@vitest-environment jsdom` comment.
export default defineConfig({
  test: {
    include: ['tests/unit/**/*.test.ts', 'tests/unit/**/*.test.tsx'],
    environment: 'node',
    testTimeout: 15000,
  },
});
