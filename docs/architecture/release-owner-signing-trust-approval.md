# Production release-signing trust approval

**Status: pending release-owner decisions.** This document requests approval; its existence does not configure production trust or enable updates. `PRODUCTION_RELEASE_TRUST_STORE` must remain `None` until the required decisions and evidence below are recorded and independently reviewed.

## Verified implementation

- Release envelopes use Ed25519 signatures over canonical, domain-separated envelope JSON. `verify_release_envelope()` requires a separately supplied `ReleaseTrustStore`, rejects revoked and unknown key IDs, and checks expected channel/platform/architecture.
- `ReleaseTrustStore` contains raw 32-byte public keys, revoked key IDs, and a sequence number. It is configuration, not itself a root of trust.
- `verify_trust_store_update()` accepts only canonical schema-1 updates with the next sequence, verified under an independently pinned offline root public key. This is a primitive; the production root is not configured and no deployed rotation process was identified.
- `PRODUCTION_RELEASE_TRUST_STORE` is currently `None`; automatic update authorization fails closed without configured trust.
- **Release publishing is INCOMPLETE.** `publish_signed_releases.py` accepts `AITUTOR_UPDATE_SIGNING_PRIVATE_KEY_B64` and `AITUTOR_UPDATE_SIGNING_KEY_ID` when invoked directly, then signs local release artifacts. The current `installers.yml` does not invoke the tool or supply those values, and no evidence reviewed here establishes that a protected `aitutor-update-signing` Actions environment is configured.
- The release publisher accepts a key ID and signs supported release envelopes, but it does not upload artifacts or write release rows to Supabase. The release schema supports channels `pilot` and `all`, platforms Windows/macOS, supported architectures, and platform-specific variants. The verifier does not itself assign organizational authority scopes to a key.
- Supabase update switches default to globally disabled and device-enabled. Enabling the global switch is a separate operational action and must not precede trust approval.

## Approval decisions

| Approval item | Accountable owner | Decision/evidence required | Status |
| --- | --- | --- | --- |
| Production signing authority | Release owner to name | Named team/person accountable for release signing and key custody | Pending |
| Production key ID | Release owner | Approved ID and confirmation it is unique and stable | Pending |
| Signing scope | Release owner | Whether the key may sign `pilot` and/or `all`, and Windows/macOS architectures and variants; define any restrictions | Pending |
| Public-key authentication | Release owner plus independent security reviewer | Out-of-band public-key delivery; independently recomputed fingerprint; reviewer identity and dated approval | Pending |
| Workflow-key binding | Release owner plus CI/security owner | If CI signing is introduced: evidence connecting the authenticated public key to the private key in a protected GitHub environment; secret provenance and access/reviewer controls | Pending |
| Offline root custody | Security owner to name | Named custodians, storage/access controls, recovery process, and authenticated root public-key fingerprint | Pending |
| Rotation authority/process | Release owner and security owner | Who approves; overlap period; sequence-update publication, deployment and rollback procedure; client behavior for gaps | Pending |
| Compromise response | Security owner to name | Revocation authority, incident contact, key disablement and trust-store distribution procedure, user impact and recovery plan | Pending |
| Global enablement | Product/operations owner to name | Named approver and explicit go/no-go evidence before setting `tutor_settings.updates_enabled` true | Pending |
| Pilot and rollout | Release owner and operations owner | Pilot audience/channel, rollout increments, monitoring, pause criteria, rollback owner and approval record | Pending |
| Pause/disable authority | Operations owner to name | Who may pause a signed release and disable global/device updates, including emergency path and audit expectations | Pending |

## Questions requiring recorded answers

1. Who owns and operates the production Ed25519 signing key, and what exact key ID is approved?
2. What public-key fingerprint was authenticated out of band, by whom, and on what date?
3. What evidence proves that this public key corresponds to the private key in the protected GitHub environment? Who independently reviewed that evidence?
4. Which channels, platforms, architectures, and variants may the key sign for? Is one key approved for every target?
5. Who controls the offline root key, and how are its fingerprint and custody independently verified?
6. Who can approve and execute rotation or revocation? What is the sequence-gap and recovery procedure for clients?
7. What is the compromised-key response, including how clients receive revocation when the signing key itself is compromised?
8. Who approves enabling global updates, starting a pilot, increasing rollout, pausing a release, or disabling updates?
9. What monitoring and rollback signals are required at each rollout step?

## Gate before implementation or enablement

Record named owners, decisions, fingerprints, and evidence links in an approved change record. Independently verify the public key before any source trust configuration is changed. Keep production trust unset and global updates disabled until that approval is complete. No key provisioning, trust-store modification, or update enablement is authorized by this document alone.
