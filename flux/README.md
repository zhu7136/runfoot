# Isolated 10500 feet-clearance pilot

This experiment branch is based on `b2e8daeaf9f14fe79a80263adb6d713d84615f42`.
The captured working-tree gait change (period 0.667 s) and logging-only base-vx
term have been restored. Main, original actions/observations, and input weights
are not overwritten. The current delivery includes the user-approved input
checkpoint and robot assets as two ordinary Git shards. No credentials or
signed URLs are included.

## Bounds

- Simulator only. No hardware SDK or robot network connection.
- One GPU, 4096 parallel environments, maximum 500 PPO updates or 1,500 s of
  training, whichever occurs first. Entire bootstrap hard deadline 2,400 s.
- Initialization watchdog 600 s; termination and result upload time reserved.
- No automatic GPU retries. A failed preflight ends this task.
- Learning rate 1e-5 is set again AFTER restoring optimizer state.
- The original command range and existing rewards remain unchanged.
- Added negative costs: clearance -0.5, straight crossover -0.5, filtered
  left/right foot contact -2.0; ramp from zero to full weight over 100 updates.

## Validation

`python flux/test_feet_safety.py` runs deterministic CPU unit tests. They do not
prove simulator readiness. On GPU, the entrypoint validates the original policy
interface, loaded USD collision envelopes, checkpoint contents, a pair-filtered
contact sensor, and an elevated simulator-only positive contact control before
training. Any mismatch fails closed.

The geometry uses oriented boxes enclosing actual USD foot collision geometry.
Its SAT gap is a conservative proxy, NOT exact mesh clearance. The foot-pair
force matrix excludes ground contact. Deterministic baseline/new short tests
cover 2.5/2.85/3.25 m/s, with the same seed/reset, an 8 s ramp, and a 10 s window.
These are screening tests, not long-horizon or hardware-safety evidence.
Contact statistics are sampled at the control step (nominally 10 ms), not at
MuJoCo's earlier 1 ms diagnostic rate, and can miss brief impacts. Survivor
counts are reported alongside survivor-conditioned speed/posture statistics.

## Delivery

`gm-run runfoot/flux/git_bootstrap.py --expected-commit COMMIT --manifest-sha SHA256 --task-id TASK_ID --num-envs 4096`
keeps the startup command below Flux's 500-character limit. The worker validates
the pinned shard manifest, each part, full input archive, and every inner file
before simulator startup. The historical private-parameter bootstrap is unused.
Both active bootstrap and training parsers accept only 4096 environments;
there is no automatic reduction on memory or runtime errors. Restoring the
original 4096 environments gives 131072 rollout samples at 32 steps per
environment. Wall-time caps still take priority over completing 500 updates.

Results use a credential-free chunked stream in the private platform full log.
Only the final resumable checkpoint (or latest checkpoint on partial failure),
explicit metrics and completion/status JSON are included. No arbitrary worker
log is bundled. Each chunk and the full bounded archive carry SHA-256; source
commit and task identity are checked by the recovering coordinator. The original
platform log must not be published: SDK output can contain sensitive fields.
The coordinator recovers binary chunks before redaction and persists only the
verified result files in the existing W&B preparation/execution record.

Eight CPU transport tests and an 8,183,402-byte synthetic checkpoint roundtrip
passed. This is a fallback application protocol, not a Flux-native upload API;
full-size streaming and recovery on this Flux image remain GPU-pilot checks.
No signed URL or broad service key is delivered to the worker.