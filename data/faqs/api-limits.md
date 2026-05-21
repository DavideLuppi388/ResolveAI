# API Rate Limits

## Default Plan Quotas

- Free: 100 requests/minute per API key
- Pro: 1,000 requests/minute per API key
- Enterprise: contract-based limits with optional dedicated capacity

## Burst Behavior

Short bursts up to 120% of plan limit may be accepted for up to 60 seconds.
Sustained excess traffic is throttled with HTTP 429 responses.

## Temporary Increase Requests

Customers can request temporary increases for launch windows or load tests by
opening a support ticket at least 48 hours in advance.
