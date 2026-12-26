# External checks of public endpoints

These grades come from free, independent online scanners. They cover only TLS and HTTP response headers on Huf's public websites. They say nothing about the Huf application you deploy yourself: run the same scanners against your own domain after following [production-hardening.md](../security/production-hardening.md).

Follow the links for the live result. Each table row records the grade on the scan date.

| Endpoint | Scanner | Grade on 2026-12-26 | Live result |
|---|---|---|---|
| huf.ai | Qualys SSL Labs (TLS) | **A** | [ssllabs.com](https://www.ssllabs.com/ssltest/analyze.html?d=huf.ai) |
| huf.ai | MDN HTTP Observatory (headers) | D- (25/100) | [observatory](https://developer.mozilla.org/en-US/observatory/analyze?host=huf.ai) |
| docs.huf.ai | MDN HTTP Observatory (headers) | D (30/100) | [observatory](https://developer.mozilla.org/en-US/observatory/analyze?host=docs.huf.ai) |
| docs.huf.ai | Qualys SSL Labs (TLS) | GitHub Pages TLS | [ssllabs.com](https://www.ssllabs.com/ssltest/analyze.html?d=docs.huf.ai) |

## Remediation

- **huf.ai headers:** [tridz-dev/huf-landing#10](https://github.com/tridz-dev/huf-landing/pull/10) adds HSTS, CSP, nosniff, frame denial, a referrer policy and a permissions policy. After it is deployed, re-scan and update this table.
- **docs.huf.ai headers:** GitHub Pages does not allow custom response headers. Moving the docs behind a CDN or the huf.ai nginx would let us set them.

## Huf application deployments

Frappe's nginx template and Huf's [docker/fast/resources/nginx/security_headers.conf](../../docker/fast/resources/nginx/security_headers.conf) set security headers for deployed instances. Operators should check their own domain with both scanners above.
