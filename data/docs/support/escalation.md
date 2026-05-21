# Production Escalation Policy

## Immediate Escalation Conditions

Escalate to human on-call when any condition below is true:

- Production API outage longer than 30 minutes
- Suspected data breach, account takeover, or unauthorized access
- Payment processing unavailable during renewal windows
- Enterprise customer reports a blocking incident with no workaround

## Tier-1 Escalation Checklist

1. Confirm account ID and plan tier
2. Collect region, timestamps, and error messages
3. Record impact scope (single tenant vs multi-tenant)
4. Trigger escalation through the `escalate_to_human` workflow

## Response Targets

- Enterprise: first human response within 15 minutes
- Pro: first human response within 1 business hour
- Starter: first human response within 4 business hours
