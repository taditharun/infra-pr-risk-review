import { afterEach, vi } from 'vitest';
import { cleanup } from '@testing-library/react';

Object.defineProperty(window, 'matchMedia', { value: vi.fn(() => ({ matches: false })) });
HTMLElement.prototype.scrollIntoView = vi.fn();
afterEach(() => { cleanup(); localStorage.clear(); vi.clearAllMocks(); });
