# Retire a closed bridge after failed ciphertext recovery

Use existing retirement after drain. Leave a live connection or an in-progress handoff under the existing owner.

The reader of an old socket can wait forever after its reconnect failed and the session was detached.

Rollback by reverting this change. No data conversion is required.
