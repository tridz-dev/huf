import { describe, it, expect, vi, beforeEach } from 'vitest';
import { createRechargeOrder, completeMockPayment } from './hufInferenceApi';

const { postMock } = vi.hoisted(() => ({ postMock: vi.fn() }));
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: postMock, get: vi.fn() } }));

async function caught(): Promise<unknown> {
  try {
    await createRechargeOrder(10);
  } catch (e) {
    return e;
  }
  return undefined;
}

describe('createRechargeOrder', () => {
  beforeEach(() => { postMock.mockReset(); });

  it('returns the order', async () => {
    postMock.mockResolvedValue({ message: { order_id: 'o1' } });
    await expect(createRechargeOrder(10)).resolves.toEqual({ order_id: 'o1' });
    expect(postMock).toHaveBeenCalledWith('huf.ai.huf_inference.api.create_recharge_order', { amount_usd: 10 });
  });

  it('maps not_supported', async () => {
    postMock.mockImplementation(() => Promise.reject(Object.assign(new Error('x'), { exception: 'frappe.exceptions.ValidationError: not_supported' })));
    expect(await caught()).toMatchObject({ code: 'not_supported' });
  });

  it('maps HTTP 404', async () => {
    postMock.mockImplementation(() => Promise.reject(Object.assign(new Error('x'), { httpStatus: 404 })));
    expect(await caught()).toMatchObject({ code: 'not_supported' });
  });

  it('rethrows other errors', async () => {
    const boom = new Error('boom');
    postMock.mockImplementation(() => Promise.reject(boom));
    expect(await caught()).toBe(boom);
  });

  it('completeMockPayment posts order id', async () => {
    postMock.mockResolvedValue({});
    await completeMockPayment('o1');
    expect(postMock).toHaveBeenCalledWith('huf.ai.huf_inference.api.complete_mock_payment', { order_id: 'o1' });
  });
});
