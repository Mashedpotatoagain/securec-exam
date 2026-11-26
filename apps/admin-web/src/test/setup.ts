import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

// Testing Library only cleans up automatically when the test globals are
// enabled; they are not, so unmount rendered trees after each test here.
afterEach(() => {
  cleanup();
});
