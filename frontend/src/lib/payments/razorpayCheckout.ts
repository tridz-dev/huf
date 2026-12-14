const CHECKOUT_SRC = 'https://checkout.razorpay.com/v1/checkout.js';

interface RazorpaySuccessResponse {
	razorpay_payment_id: string;
	razorpay_order_id: string;
	razorpay_signature?: string;
}

interface RazorpayFailureResponse {
	error?: { code?: string; description?: string; reason?: string };
}

interface RazorpayOptions {
	key: string;
	order_id: string;
	amount: number;
	currency: string;
	name: string;
	description?: string;
	prefill?: { email?: string };
	handler: (response: RazorpaySuccessResponse) => void;
	modal?: { ondismiss?: () => void };
}

interface RazorpayInstance {
	open(): void;
	on(event: 'payment.failed', cb: (response: RazorpayFailureResponse) => void): void;
}

type RazorpayConstructor = new (options: RazorpayOptions) => RazorpayInstance;

declare global {
	interface Window {
		Razorpay?: RazorpayConstructor;
	}
}

export interface OpenRazorpayCheckoutOptions {
	keyId: string;
	orderId: string;
	amount: number;
	currency: string;
	name?: string;
	description?: string;
	prefillEmail?: string;
}

export type RazorpayCheckoutResult =
	| { status: 'paid'; paymentId: string; orderId: string; signature?: string }
	| { status: 'dismissed' }
	| { status: 'failed'; reason: string };

let loadPromise: Promise<void> | null = null;

export function loadRazorpay(): Promise<void> {
	if (typeof window !== 'undefined' && window.Razorpay) return Promise.resolve();
	if (loadPromise) return loadPromise;
	loadPromise = new Promise<void>((resolve, reject) => {
		const script = document.createElement('script');
		script.src = CHECKOUT_SRC;
		script.async = true;
		script.onload = () => resolve();
		script.onerror = () => {
			script.remove();
			loadPromise = null;
			reject(new Error('Failed to load Razorpay checkout'));
		};
		document.head.appendChild(script);
	});
	return loadPromise;
}

export async function openRazorpayCheckout(opts: OpenRazorpayCheckoutOptions): Promise<RazorpayCheckoutResult> {
	await loadRazorpay();
	const Razorpay = window.Razorpay;
	if (!Razorpay) return { status: 'failed', reason: 'Razorpay checkout is unavailable' };

	return new Promise<RazorpayCheckoutResult>((resolve) => {
		let settled = false;
		let lastError: string | null = null;
		const settle = (result: RazorpayCheckoutResult) => {
			if (settled) return;
			settled = true;
			resolve(result);
		};
		const rzp = new Razorpay({
			key: opts.keyId,
			order_id: opts.orderId,
			amount: opts.amount,
			currency: opts.currency,
			name: opts.name ?? 'HUF Wallet',
			description: opts.description,
			// Email only: never prefill a phone number we do not have; Razorpay may show its own saved contact.
			prefill: opts.prefillEmail ? { email: opts.prefillEmail } : undefined,
			handler: (response) =>
				settle({
					status: 'paid',
					paymentId: response.razorpay_payment_id,
					orderId: response.razorpay_order_id,
					signature: response.razorpay_signature,
				}),
			modal: {
				// Razorpay keeps its modal open after payment.failed so the user can retry;
				// only a dismissal after a failure counts as failed.
				ondismiss: () => settle(lastError ? { status: 'failed', reason: lastError } : { status: 'dismissed' }),
			},
		});
		rzp.on('payment.failed', (response) => {
			lastError = response?.error?.description || response?.error?.reason || 'Payment failed';
		});
		rzp.open();
	});
}
