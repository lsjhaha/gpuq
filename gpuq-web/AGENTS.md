# GPUQ experiments

Read [SKILL.md](skills/gpuq-experiments/SKILL.md) before writing training or evaluation code. Run `./scripts/gpuq-web capabilities` to identify the instance. Use `./scripts/gpuq-web guide --local` for the offline guide.

Keep the project's experiment names and matrix axes. Use a standard TensorBoard writer with `TENSORBOARD_LOG_DIR`. Declare checkpoint inputs from their producer. Preview with `./scripts/gpuq-web plan FILE`, check the allowed hosts, then submit authorized runs with a stable key. Follow progress with `./scripts/gpuq-web progress RUN_ID --watch`. Check existing receipts before submitting to an externally managed sweep.
