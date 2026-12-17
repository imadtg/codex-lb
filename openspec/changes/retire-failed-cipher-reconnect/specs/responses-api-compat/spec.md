## ADDED Requirements

### Requirement: Retire a closed bridge after failed ciphertext recovery

If a bridge cannot reconnect after invalid encrypted content, it MUST return the original rejection once and retire the closed connection after drain. It MUST NOT start a third attempt or close a replacement connection.

#### Scenario: Reconnection fails

- **WHEN** the provider rejects encrypted content and the recovery connection fails
- **THEN** the client receives the original error and the old reader and its receive waiter terminate.
