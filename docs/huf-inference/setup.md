# HUF Inference setup

The HUF side of HUF Inference (AI Provider "HUF Inference", HUF Wallet UI, connect by email OTP) needs a running gateway, Razorpay and ERPNext behind it. Setup lives in the gateway repo:

- Whole system, setup order, money flows, go-live checklist: `huf_gateway/docs/setup/full-stack.md`
- ERPNext side from zero: `huf_gateway/docs/setup/erpnext.md`

On the HUF site only the gateway base URL (`api_base_url` on the "HUF Inference" AI Provider, default `https://inference.huf.ai`) and the installation key obtained through the Connect UI are configured. Pricing, Razorpay and ERPNext settings are not stored in HUF.
