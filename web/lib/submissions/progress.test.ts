import { describe, expect, it } from "vitest";

import { describeProgress, type LatestJob, stepsFor } from "@/lib/submissions/progress";

const processing = { redaction_status: "processing" as const, linked_post_id: null };

function job(stage: LatestJob["stage"], status: LatestJob["status"], attempts = 1): LatestJob {
  return { stage, status, attempts, max_attempts: 5, last_error: null };
}

describe("describeProgress", () => {
  it.each([
    [job("extract", "queued", 0), "uploaded", false],
    [job("extract", "running"), "extracting", false],
    [job("redact", "queued", 0), "redacting", false],
    [job("redact", "running"), "redacting", false],
    [job("redact", "waiting_review"), "waiting_review", true],
    [job("structure", "running"), "structuring", false],
    [job("structure", "succeeded"), "draft_ready", true],
  ] as const)("%o → %s (done: %s)", (latest, phase, done) => {
    expect(describeProgress(latest, processing)).toMatchObject({ phase, done });
  });

  it("a queued job that already ran once is being retried", () => {
    expect(describeProgress(job("redact", "queued", 2), processing)).toMatchObject({
      phase: "redacting",
      retrying: true,
      done: false,
    });
  });

  it("a dead job fails at its own step and stops polling", () => {
    expect(describeProgress(job("redact", "dead", 5), processing)).toEqual({
      phase: "failed",
      failed_at: "redacting",
      retrying: false,
      done: true,
    });
  });

  it("uploads from before the job queue fall back to the redaction status", () => {
    expect(describeProgress(null, { redaction_status: "cleared", linked_post_id: "p1" }).phase).toBe(
      "draft_ready",
    );
    expect(describeProgress(null, { redaction_status: "cleared", linked_post_id: null }).phase).toBe(
      "redacted",
    );
    expect(describeProgress(null, { redaction_status: "failed", linked_post_id: null }).phase).toBe(
      "failed",
    );
    expect(describeProgress(null, processing).done).toBe(true); // nothing will move it
  });
});

describe("stepsFor", () => {
  const labels = (steps: { label: string }[]) => steps.map((s) => s.label);
  const states = (steps: { state: string }[]) => steps.map((s) => s.state);

  it("shows the five normal steps with the current one in progress", () => {
    const steps = stepsFor(describeProgress(job("redact", "running"), processing));

    expect(labels(steps)).toEqual(["Uploaded", "Extracting", "Redacting", "Structuring", "Draft ready"]);
    expect(states(steps)).toEqual(["done", "done", "current", "upcoming", "upcoming"]);
  });

  it("adds the review step only while a review is pending", () => {
    const steps = stepsFor(describeProgress(job("redact", "waiting_review"), processing));

    expect(labels(steps)).toContain("Waiting for review");
    expect(states(steps)).toEqual(["done", "done", "done", "current", "upcoming", "upcoming"]);
  });

  it("marks every step done when the draft is ready", () => {
    const steps = stepsFor(describeProgress(job("structure", "succeeded"), processing));

    expect(new Set(states(steps))).toEqual(new Set(["done"]));
  });

  it("marks the step that failed", () => {
    const steps = stepsFor(describeProgress(job("extract", "dead"), processing));

    expect(states(steps)).toEqual(["done", "failed", "upcoming", "upcoming", "upcoming"]);
  });
});
