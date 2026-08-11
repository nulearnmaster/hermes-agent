# Hermes Hindsight zero-base recovery success case

Date: 2026-08-11  
Status: independently verified PASS  
Code commit: `51aafa64127c31557e3921a4fc9032c0486c08e7`

## Executive result

Hermes memory returned to normal operation after four coordinated changes:

1. The Buzz envelope parser was hardened so only the human message body is retained.
2. Existing contaminated Hindsight banks were wiped through the public API after a verified forensic snapshot.
3. Each active Hermes identity received an explicit profile, `HERMES_HOME`, bank, and retain source.
4. Fresh cold-start canaries proved clean retention, recall, and cross-bank isolation.

The final production registry contained exactly two intended banks and no stray banks. The retained canary document contained zero Buzz scaffold markers such as `[Base]`, `[Context]`, `[Buzz event]`, `Channel:`, `Tags:`, or `Parsed:`.

## Initial failure modes

The incident combined parser and environment-routing failures:

- Production Buzz prompts contain a human message inside a larger transport envelope. Earlier parsing could over-block valid content, accept malformed metadata boundaries, or leave a trailer after `Tags:` in retained text.
- A global `active_profile=developer` setting was being used implicitly by generic Hermes launches. This is a convenience setting, not a safe identity router.
- Multiple logical identities could therefore inherit the same profile home, state database, Soul, and memory configuration.
- Historical banks already contained transport scaffold and mixed-role memories. Selective surgery would have been harder to verify than a backed-up zero-base reset.

Non-Hermes runtimes were explicitly excluded: `codex-acp` and `claude-agent-acp` do not inherit Hermes profiles.

## Parser v11

The implementation is in:

- `acp_adapter/buzz_fallback.py`
- `tests/agent/test_memory_harness_envelope.py`
- `tests/fixtures/real_buzz_mention_envelope_v10.txt`
- `tests/fixtures/real_buzz_mention_task_list_v11.txt`
- `tests/fixtures/real_buzz_mention_task_list_v11.expected.txt`
- `tests/fixtures/real_buzz_mention_working_on_v11.txt`
- `tests/fixtures/real_buzz_mention_working_on_v11.expected.txt`

The parser fixes three production defects:

1. **Over-blocking:** envelope detection and content extraction are separated so ordinary text that merely mentions envelope-like strings remains unchanged.
2. **Metadata boundary validation:** only a structurally valid terminal metadata section can close an envelope.
3. **Post-`Tags:` trailer handling:** unexpected material after the terminal tags/parsed area is rejected for memory instead of being retained.

Validation performed before live installation:

- focused parser and memory integration tests passed;
- a 170-case production-envelope corpus passed 170/170;
- reviewed source bytes were matched to installed live bytes;
- cold-start behavior, not only import paths, was used as the final proof.

## Frozen pre-wipe inventory

Both Hindsight servers reported API 0.9.0 and healthy database connectivity.

| API | Banks | Units | Documents |
|---|---:|---:|---:|
| 9177 test/embedded | 2 | 441 | 17 |
| 9178 production | 16 | 12,907 | 92 |
| **Total** | **18** | **13,348** | **109** |

The production inventory contained configured, legacy, and archive banks. No mental models or directives were present. The exact bank IDs were frozen before destructive work, and the manifest was revalidated after an independent auto-create experiment.

## Forensic rollback boundary

Two official pre-reset database snapshots were created and verified before deletion:

| API | Artifact | SHA-256 | Integrity evidence |
|---|---|---|---|
| 9177 | `hindsight-9177-pre-reset.zip` | `dc8e4dec967b25ce68fdde546761f0ddc69dec5b71eabd464f5d2a2f09dbc78a` | ZIP test clean; 13,161 rows across 20 tables |
| 9178 | `hindsight-9178-pre-reset.zip` | `87b7c4d1790cc755a4a34d3524698adb4b35036986ddaad2e3de0ae89334a526` | ZIP test clean; 383,107 rows across 20 tables |

An initial 9177 attempt accidentally targeted a separate empty PostgreSQL instance. It failed before destructive work, was stopped, and its 22-byte artifact was preserved with a `FAILED-empty` label rather than misrepresented as a backup. The successful snapshot explicitly targeted the verified live database.

Snapshots are forensic rollback artifacts only. They are not eligible for automatic re-import into clean banks.

## Owner-approved environment contract

Profiles themselves are never shared. Only reviewed policy values such as model, tools, and compression settings may be copied as a template.

| Hermes identity | Explicit profile | Dedicated bank | Retain source | Memory |
|---|---|---|---|---|
| Hermes Default | `hermes-default` | `hermes-default-v1` | `hermes:hermes-default` | ON |
| DeepSeek Dev v4 | `deepseek-dev-v4` | `deepseek-dev-v4-v1` | `hermes:deepseek-dev-v4` | ON |

Each Buzz managed-agent record was pinned to a custom harness that exports the correct profile-specific `HERMES_HOME`. Live worker environment readback confirmed that both identities were routed to their own profile homes instead of inheriting the global active profile.

The separation boundary includes:

- `HERMES_HOME`;
- `state.db` and session state;
- Soul identity;
- Hindsight configuration;
- bank ID and retain source.

## Safe wipe procedure

Hindsight automatically creates a missing bank on retain. That behavior makes writer quiescence a hard precondition: a single retain during deletion could recreate a stray bank.

The frozen writer set contained 25 processes:

- 20 Hermes ACP workers;
- two gateways;
- three serve processes.

Execution order:

1. Send graceful `SIGTERM` to the exact writer set.
2. Stop launchd jobs that respawned gateways and temporarily boot out the root gateway job.
3. Verify live memory writers = 0.
4. Verify pending operations = 0 on both APIs.
5. Delete all 18 frozen bank IDs through `Hindsight.delete_bank(bank_id)`.
6. Require `success=True` for every delete response.
7. Verify `list_banks` returns zero on both APIs.
8. Independently query every former bank and require 0 units and 0 documents.
9. Recreate only the two owner-approved production banks.

Post-delete state before canaries:

- 9177 registered banks: 0;
- 9178 registered banks: exactly `hermes-default-v1` and `deepseek-dev-v4-v1`;
- both approved banks: 0 units, 0 documents, 0 pending operations;
- stray banks: 0.

## Gateway restoration and recorded deviation

The original root and Operations Desk gateways were restored after the zero verification.

An official root start command followed global `active_profile=developer` and generated an unintended `gateway-developer` launch definition. The job was immediately stopped and the new plist was quarantined. Final live services were exactly the original root gateway and Operations Desk gateway.

This deviation is important evidence that global active-profile state must not be treated as identity routing. Future generic Hermes agents require explicit profile pins, and the global-default behavior needs a separate fail-closed design.

## Cold-start retain and recall canaries

Both identities started fresh workers after the wipe. Logs showed Hindsight registered, initialized, and activated against the correct bank. Each worker returned its exact nonce response.

| Bank | Document | Original text SHA-256 | Own nonce | Other nonce | Scaffold markers | Extracted units | Recall result |
|---|---|---|---:|---:|---:|---|---|
| `hermes-default-v1` | `911aa38e-f851-456b-886b-6b47c79e26df` | `8b53a931de7e885409d8da151c0b2794ccaeb3786f128b08f4500770af219847` | 1 | 0 | 0 | 1 experience + 1 observation | own nonce recalled; other nonce absent |
| `deepseek-dev-v4-v1` | `5d703ec2-13e9-473e-982e-b1f4e8b8ab98` | `5207158fdc4d379847a1c8a7154c3288d27eb9f9f1686ab91ba09315c9b91c6f` | 1 | 0 | 0 | 0 | clean document retained; terse reply produced no recallable fact |

Both retain operations completed without error and used the expected source, profile tag, and agent identity. The DeepSeek canary's zero extracted facts is not hidden: the response was intentionally terse. It proves clean document retention and isolation, while the Hermes Default canary supplies the positive recall proof.

## Acceptance gates and final verdict

Independent review verified:

- both gateways restored and alive;
- 9178 contains exactly the two approved banks;
- 9177 contains no banks;
- no stray banks or pending operations;
- retained human content contains zero transport scaffold markers;
- the Hermes Default nonce is confined to its own bank;
- the DeepSeek nonce does not contaminate the Hermes Default bank.

Final verdict: **PASS — normal operation restored.**

## Reusable runbook

For a future reset or migration:

1. Scope the exact runtimes and identities; do not infer Hermes profile effects for other ACP runtimes.
2. Freeze a complete bank manifest and pending-operation count.
3. Create, hash, and integrity-test a live-database snapshot.
4. Define the post-reset identity-to-profile-to-bank contract before deleting anything.
5. Pin each managed identity to an explicit harness and verify the live worker environment.
6. Quiesce every memory writer and suppress automatic respawn.
7. Revalidate the manifest and pending count.
8. Delete only the frozen IDs through the public API.
9. Prove zero through both registry enumeration and per-ID stats.
10. Recreate only approved banks.
11. Restore every temporarily stopped service and verify its exact environment.
12. Cold-start the real runtime and prove clean retain, positive recall, and cross-bank isolation.
13. Obtain an independent final verdict before declaring normal operation.

Rollback rule: if snapshot integrity, writer-zero, pending-zero, delete receipts, zero verification, gateway restoration, or canary isolation fails, stop normal sessions and return to the last verified gate. Do not silently import the forensic snapshot or continue with a partially verified registry.

## Remaining non-blocking work

- Replace or constrain global `active_profile=developer` behavior so an unpinned generic Hermes identity cannot silently inherit an unrelated profile.
- Refine the two Souls and tune token/compression policy through one-knob-at-a-time A/B tests.
- Keep the initial clean settings unchanged until supported configuration keys and measured context pressure justify a change.

## Security and publication notes

This report intentionally excludes private keys, authentication tags, credentials, raw user conversation content, and secret configuration values. Public identifiers are limited to reproducibility receipts and non-secret hashes.
