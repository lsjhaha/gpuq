# Checkpoint evaluation and failure limits

Read `gpuq-web capabilities` and check for `autopilot` before using these options. The following manifest assumes a project with matching scripts and a training process that publishes step 12,000. Set the workspace, commands and allowed servers for the project. Check the stage count, inputs and server list with `gpuq-web plan FILE` before submitting.

```json
{
  "project": "landcover",
  "experiment": "baseline",
  "workspace": "/workspace/landcover",
  "scope": {"allowed_servers": ["atlas-01"]},
  "autopilot": {"max_in_flight": 4, "pause_after_failures": 2},
  "stages": {
    "train": {
      "command": "python train.py --out {output_dir} --resume \"$GPUQ_RESUME_FROM\"",
      "outputs": {"ckpt": "step-12000.pt"},
      "retry": {"max_retries": 1, "exit_codes": [75], "resume_from": "ckpt"}
    },
    "evaluate": {
      "when": "checkpoint",
      "needs": ["train"],
      "inputs": {"model": "train.ckpt"},
      "command": "python evaluate.py --model {inputs.model}"
    },
    "review": {
      "needs": ["evaluate", "train"],
      "condition": {"stage": "evaluate", "metric": "val/accuracy", "op": ">=", "value": 0.9},
      "inputs": {"model": "train.ckpt"},
      "command": "python review.py --model {inputs.model}"
    }
  }
}
```

## Publishing a checkpoint

Write the model to a temporary file, close it and atomically rename it to `step-12000.pt`. Create `step-12000.pt.ready` in the same directory last. Keep both files unchanged. While training runs, GPUQ checks for a readable, nonempty model file and its ready marker. Normal output validation applies after training finishes.

Declare a separate output and evaluation stage for each checkpoint. Each producer in `needs` must supply an input. Reserve an extra concurrency slot so the evaluation can start alongside training.

## Starting the next stage

Here, evaluation writes `val/accuracy` to TensorBoard. The review stage waits for its dependencies and runs when the final accuracy reaches 0.9. A false condition marks the stage and automatic dependents as inapplicable. A missing metric blocks the stage. Supported operators are `>`, `>=`, `<`, `<=`, `==` and `!=`. Flush and close the writer on exit.

## Limiting failures

- `max_in_flight` counts queued, running, paused and verifying jobs for a submission. With only `pause_after_failures` set, the same number also limits work in flight.
- Failures with the same stage, category and exit code count toward the limit. At the threshold GPUQ stops releasing new jobs for this run. Existing queued and running jobs keep their state. Inspect `GET /api/v2/runs/paused`, address the cause and use `gpuq-web resume-run RUN_ID` to clear the count and release subsequent branches.
- A retry requires a confirmed start and failure with a listed exit code. Set the retry budget from 1 to 3. Lost connections, cancellations and cleanup warnings do not trigger retries. Each attempt gets a new output directory.
- With `resume_from`, GPUQ requires the previous artifact and its ready marker. The next attempt receives its path in `GPUQ_RESUME_FROM`. The training script should accept an empty path on the first attempt.

## Reusing a finished stage

To adopt an existing output, add `"adopt":[{"variant":0,"stage":"train","server":"atlas-01","output_dir":"/workspace/landcover/existing"}]` at the top level. Check the original settings and seed first. Declare outputs and metrics so GPUQ can validate the artifacts before marking the stage complete.
