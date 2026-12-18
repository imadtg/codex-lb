# Responses conversation driver

The [standalone driver](../scripts/continuity_lab.py) checks [Responses compatibility](../openspec/specs/responses-api-compat/spec.md) across successive requests. It uses only Python's standard library. Its two upstream identities are fake. Keep a disposable proxy disconnected from live accounts.

1. Configure two synthetic credentials with bearer tokens `lab-a` and `lab-b`, both advertising `gpt-5.4`. Set the test proxy's upstream Responses URL to `http://127.0.0.1:18891/responses`. Use HTTP streaming, no refresh or background discovery, and accept client token `lab-client`. Start the proxy on another loopback port.
2. Point the driver at the test proxy. It owns the simulated provider for one conversation and closes it on exit. Use a fresh proxy state for each case.

```sh
python -I scripts/continuity_lab.py --url http://127.0.0.1:8090/v1/responses --case tool
python -I scripts/continuity_lab.py --url http://127.0.0.1:8090/v1/responses --seed 4
```

The cases cover stale anchors after quota loss, loss and recovery of model metadata, visible or accepted failure, exhaustion, opaque summary rejection, summary retention and a local tool result. Seeded cases mix six steps. A proxy that always forwards full history can pass without using anchors. Interpret an unexercised stale ID accordingly. The runner expects sticky healthy owners, exactly one terminal event and a native reset timestamp. These are product goals, not universal API requirements.

The fixture accepts JSON POSTs with Content-Length, emits JSON errors or SSE, and checks two bearer identities. Proxies with a different upstream protocol need a transport adapter. Reuse `play` for the client and `Provider.attempt` at the simulated provider boundary. The driver does not test OAuth, quotas at a real provider or a specific database. Run the [negative controls](../tests/unit/test_continuity_driver.py) to verify detection of duplicate sends, lost input, wrong mode, repeated text and wrong reset.

For fixed workloads, seeded exploration and cross-build metrics, use the [continuity benchmark](continuity-benchmark.md).
