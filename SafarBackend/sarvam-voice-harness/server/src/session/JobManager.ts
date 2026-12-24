import { randomUUID } from 'node:crypto';
import type { DeepWorkJob, DeepWorkResult } from '../../../shared/protocol.js';

export type JobRunner = (prompt: string) => Promise<DeepWorkResult>;

export interface JobManagerCallbacks {
  onUpdate: (job: DeepWorkJob) => void;
  onComplete: (job: DeepWorkJob) => void;
}

/**
 * Non-blocking asynchronous background job manager for flagship `sarvam-105b` deep-work tasks.
 * `enqueue()` returns immediately so the fast voice loop never awaits slow reasoning or tools.
 */
export class JobManager {
  private readonly jobs = new Map<string, DeepWorkJob>();

  constructor(
    private readonly runner: JobRunner,
    private readonly callbacks: JobManagerCallbacks,
  ) {}

  enqueue(prompt: string): DeepWorkJob {
    const job: DeepWorkJob = {
      jobId: `job_${randomUUID().slice(0, 8)}`,
      status: 'queued',
      prompt,
      startedAt: new Date().toISOString(),
    };
    this.jobs.set(job.jobId, job);
    this.callbacks.onUpdate({ ...job });

    // Intentionally detached from caller flow — never awaited in the voice loop.
    queueMicrotask(() => {
      void this.execute(job);
    });

    return { ...job };
  }

  private isLive(job: DeepWorkJob): boolean {
    return this.jobs.get(job.jobId) === job;
  }

  private async execute(job: DeepWorkJob): Promise<void> {
    // The job may have been cleared between enqueue() and this microtask.
    if (!this.isLive(job)) return;

    const startedMs = performance.now();
    job.status = 'running';
    this.callbacks.onUpdate({ ...job });

    try {
      const result = await this.runner(job.prompt);
      if (!this.isLive(job)) return;
      job.status = 'completed';
      job.result = result;
      job.completedAt = new Date().toISOString();
      job.durationMs = Math.round(performance.now() - startedMs);
      this.callbacks.onUpdate({ ...job });
      this.callbacks.onComplete({ ...job });
    } catch (err) {
      if (!this.isLive(job)) return;
      job.status = 'failed';
      job.error = err instanceof Error ? err.message : 'Deep-work job failed.';
      job.completedAt = new Date().toISOString();
      job.durationMs = Math.round(performance.now() - startedMs);
      this.callbacks.onUpdate({ ...job });
      this.callbacks.onComplete({ ...job });
    }
  }

  counts(): { active: number; completed: number } {
    let active = 0;
    let completed = 0;
    for (const job of this.jobs.values()) {
      if (job.status === 'queued' || job.status === 'running') active += 1;
      if (job.status === 'completed' || job.status === 'failed') completed += 1;
    }
    return { active, completed };
  }

  clear(): void {
    this.jobs.clear();
  }
}
