# Isolated 10500 feet-clearance pilot

This code-only branch is based on `b2e8daeaf9f14fe79a80263adb6d713d84615f42`.
The captured working-tree gait change (period 0.667 s) and logging-only base-vx
term have been restored. Main, original actions/observations, and input weights
are not overwritten. Checkpoints/assets and private configuration are supplied
separately, never committed here.

## Bounds

- Simulator only. No hardware SDK or robot network connection.
- One GPU, 256 parallel environments, maximum 500 PPO updates or 1,500 s of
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

`gm-run runfoot/flux/bootstrap.py --transfer-file flux/transfer.json --expected-commit COMMIT`
keeps the startup command below Flux's 500-character limit. Flux task parameters
replace the empty `flux/transfer.json` template privately with the hashed input
archive URL and single-object signed output PUT URL/headers before startup.
The coordinator reads back the private parameters before starting the task.
Runtime-specific URLs are never committed. No broad W&B key or GitHub token is sent
to the worker. The final archive contains JSON events, update metrics, paired
evaluations, checkpoint, and completion metadata. The coordinator must read it
back and verify the checkpoint hash before claiming success. W&B requires the
coordinator's supported file-finalization notification after the worker's PUT;
the worker does not receive the account credential for that notification.