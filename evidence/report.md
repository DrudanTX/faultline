# Faultline run 8476184130a24612a863f1019dd933aa

Target: vulnerable | provider: local

Exploration: {'paths': 500, 'states': 23, 'pruned': 0, 'reason': 'path_limit', 'seconds': 0.017040791921317577, 'first_failure_seconds': 0.0005685829091817141}

Sandbox: local_discovery_only

## event_idempotency

Expected: 1. Observed: 2.
Original: order → inspect → charge → deliver → duplicate
Minimized: order → charge → deliver → duplicate
Minimization attempts: 11
Replay: faultline reproduce 70b58dc9d38a4dcd90030bf32cba3d78
Regression: faultline regression generate 70b58dc9d38a4dcd90030bf32cba3d78

Trace (causal parent IDs in brackets)

- n1: order ← []
- n2: charge ← ['n1']
- n3: payment.succeeded ← ['n2']
- n4: deliver ← ['n1']
- n5: deliver event ← ['n4', 'n3']
- n6: record status ← ['n5']
- n7: record fulfilled ← ['n5']
- n8: record processed ← ['n5']
- n9: duplicate ← ['n1']
- n10: deliver event ← ['n9', 'n3', 'n5']
- n11: record fulfilled ← ['n10']

Evidence

```json
{
  "payments": [
    {
      "id": "sim_pi_1",
      "amount": 4999,
      "currency": "usd",
      "status": "succeeded",
      "charge_id": "sim_ch_1"
    }
  ],
  "refunds": [],
  "merchant": {
    "order": true,
    "amount": 4999,
    "currency": "usd",
    "status": "paid",
    "payment_id": "sim_pi_1",
    "fulfilled": [
      [
        "sim_evt_1",
        "delivery-1"
      ],
      [
        "sim_evt_1",
        "delivery-2"
      ]
    ],
    "refund_records": [],
    "processed": [
      "sim_evt_1"
    ]
  }
}
```
