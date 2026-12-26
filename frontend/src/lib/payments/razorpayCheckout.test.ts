// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';

type Opts = {
	handler: (r: { razorpay_payment_id: string; razorpay_order_id: string; razorpay_signature?: string }) => void;
	modal: { ondismiss: () => void };
	name: string;
};

let last: FakeRazorpay;
class FakeRazorpay {
	opts: Opts;
	failedCb?: (r: unknown) => void;
	constructor(opts: Opts) {
		this.opts = opts;
		last = this;
	}
	on(_e: string, cb: (r: unknown) => void) {
		this.failedCb = cb;
	}
	open() {}
}

async function fresh() {
	vi.resetModules();
	return import('./razorpayCheckout');
}

const base = { keyId: 'k', orderId: 'o1', amount: 1000, currency: 'USD' };

beforeEach(() => {
	document.head.innerHTML = '';
	delete (window as { Razorpay?: unknown }).Razorpay;
});

describe('razorpayCheckout', () => {
	it('loads the script once and retries after an error', async () => {
		const { loadRazorpay } = await fresh();
		const p1 = loadRazorpay();
		const p2 = loadRazorpay();
		expect(p1).toBe(p2);
		expect(document.querySelectorAll('script[src*="checkout.razorpay.com"]').length).toBe(1);
		document.querySelector('script')!.dispatchEvent(new Event('error'));
		await expect(p1).rejects.toThrow();
		const p3 = loadRazorpay();
		expect(document.querySelectorAll('script[src*="checkout.razorpay.com"]').length).toBe(1);
		document.querySelector('script')!.dispatchEvent(new Event('load'));
		await expect(p3).resolves.toBeUndefined();
	});

	it('resolves immediately when window.Razorpay exists', async () => {
		(window as unknown as { Razorpay: unknown }).Razorpay = FakeRazorpay;
		const { loadRazorpay } = await fresh();
		await loadRazorpay();
		expect(document.querySelector('script')).toBeNull();
	});

	it('resolves paid', async () => {
		(window as unknown as { Razorpay: unknown }).Razorpay = FakeRazorpay;
		const { openRazorpayCheckout } = await fresh();
		const p = openRazorpayCheckout(base);
		await Promise.resolve();
		await Promise.resolve();
		expect(last.opts.name).toBe('HUF Wallet');
		last.opts.handler({ razorpay_payment_id: 'p1', razorpay_order_id: 'o1', razorpay_signature: 's' });
		await expect(p).resolves.toEqual({ status: 'paid', paymentId: 'p1', orderId: 'o1', signature: 's' });
	});

	it('resolves dismissed', async () => {
		(window as unknown as { Razorpay: unknown }).Razorpay = FakeRazorpay;
		const { openRazorpayCheckout } = await fresh();
		const p = openRazorpayCheckout(base);
		await Promise.resolve();
		await Promise.resolve();
		last.opts.modal.ondismiss();
		await expect(p).resolves.toEqual({ status: 'dismissed' });
	});

	it('resolves failed only on dismiss after a failure', async () => {
		(window as unknown as { Razorpay: unknown }).Razorpay = FakeRazorpay;
		const { openRazorpayCheckout } = await fresh();
		const spy = vi.fn();
		const p = openRazorpayCheckout(base).then((r) => {
			spy();
			return r;
		});
		await Promise.resolve();
		await Promise.resolve();
		last.failedCb!({ error: { description: 'Card declined' } });
		await Promise.resolve();
		expect(spy).not.toHaveBeenCalled();
		last.opts.modal.ondismiss();
		await expect(p).resolves.toEqual({ status: 'failed', reason: 'Card declined' });
	});
});
