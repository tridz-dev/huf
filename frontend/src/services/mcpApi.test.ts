import { beforeEach, describe, expect, it, vi } from 'vitest';
import { db } from '@/lib/frappe-sdk';
import { getReadableMCPServer } from './mcpApi';

vi.mock('@/lib/frappe-sdk', () => ({ db: { getDoc: vi.fn() }, call: { get: vi.fn(), post: vi.fn() } }));

beforeEach(() => vi.clearAllMocks());

describe('getReadableMCPServer', () => {
  it('returns the document when it can be read', async () => {
    vi.mocked(db.getDoc).mockResolvedValue({ name: 'S', enabled: 1 } as never);
    expect(await getReadableMCPServer('S')).toEqual({ name: 'S', enabled: 1 });
  });

  it.each([
    [{ httpStatus: 403 }],
    [{ exc_type: 'PermissionError' }],
    [{ exception: 'frappe.exceptions.PermissionError: nope' }],
    [{ message: 'x', originalError: { status: 403 } }],
  ])('returns null quietly on a 403 (%j)', async (err) => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(db.getDoc).mockRejectedValue(err);
    expect(await getReadableMCPServer('S')).toBeNull();
    expect(log).not.toHaveBeenCalled();
    log.mockRestore();
  });

  it('still throws other failures', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(db.getDoc).mockRejectedValue({ httpStatus: 500, message: 'boom' });
    await expect(getReadableMCPServer('S')).rejects.toThrow();
    log.mockRestore();
  });
});
