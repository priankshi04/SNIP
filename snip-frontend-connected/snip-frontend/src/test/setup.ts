import '@testing-library/jest-dom';
import { afterEach } from 'vitest';

// A signed-in test leaves a cookie behind; every test starts signed out.
afterEach(() => {
  document.cookie.split(';').forEach((c) => {
    const name = c.split('=')[0].trim();
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  });
});

// Newer Node versions expose an experimental global `localStorage` that has no
// methods unless started with --localstorage-file, and it shadows jsdom's.
// Provide a plain in-memory Storage so tests behave the same everywhere.
function createMemoryStorage(): Storage {
  let store: Record<string, string> = {};
  return {
    get length() {
      return Object.keys(store).length;
    },
    clear: () => {
      store = {};
    },
    getItem: (key: string) => (key in store ? store[key] : null),
    key: (index: number) => Object.keys(store)[index] ?? null,
    removeItem: (key: string) => {
      delete store[key];
    },
    setItem: (key: string, value: string) => {
      store[key] = String(value);
    },
  };
}

for (const name of ['localStorage', 'sessionStorage'] as const) {
  const current = (globalThis as unknown as Record<string, Storage | undefined>)[name];
  if (!current || typeof current.clear !== 'function') {
    Object.defineProperty(globalThis, name, {
      value: createMemoryStorage(),
      configurable: true,
      writable: true,
    });
  }
}
