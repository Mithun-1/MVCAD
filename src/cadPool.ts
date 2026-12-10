import type { CadTask, TaskFillet } from './cadPlan.ts';
import type { TaskResult } from './cadTask.ts';

export type CadTaskRequest = { id: number; task: CadTask };
export type CadTaskReply = { id: number; result?: TaskResult; error?: string; planFailure?: boolean };
export type CadWorkerLike = {
  postMessage: (message: CadTaskRequest) => void;
  terminate: () => void;
  onmessage: ((event: { data: CadTaskReply }) => void) | null;
  onerror: ((event: { message?: string }) => void) | null;
};
type Job = {
  task: CadTask;
  id: number;
  resolve: (result: TaskResult) => void;
  reject: (error: Error) => void;
  // Fillets left out of the task because the kernel never finished them.
  stalled?: TaskFillet[];
};
type Slot = { worker: CadWorkerLike; job?: Job; timer?: ReturnType<typeof setTimeout> };

// A build that a newer one replaced. Its unstarted tasks are dropped.
export class CadCancelled extends Error {
  cancelled = true;
}

const resultBytes = (result: TaskResult) =>
  result.brep.length * 2 +
  result.positions.byteLength +
  result.normals.byteLength +
  result.indices.byteLength +
  result.edges.reduce((sum, edge) => sum + edge.positions.byteLength, 0);

// Runs the tasks of a CAD plan on worker threads, each with its own kernel.
// A task is identified by a digest of everything that shapes it, so results
// are kept: an edit rebuilds only the tasks it changed, and switching the end
// caps or previewing a fillet reuses every other one.
export class CadPool {
  private sequence = 0;
  private slots: Slot[] = [];
  private queue: Job[] = [];
  private cache = new Map<string, TaskResult>();
  private cached = 0;
  private pending = new Map<string, Promise<TaskResult>>();
  private factory: () => CadWorkerLike;
  private size: number;
  private limit: number;
  private patience: number;
  // No worker could be started at all. The caller runs tasks itself.
  unavailable = false;
  // The kernel's fillet can run without end on a surface it cannot handle.
  // A task with fillets that takes longer than `filletSeconds` is stopped and
  // built again without them, with a warning in their place.
  constructor(
    factory: () => CadWorkerLike,
    size: number,
    cacheBytes = 256 * 1024 * 1024,
    filletSeconds = 120,
  ) {
    this.factory = factory;
    this.size = Math.max(1, size);
    this.limit = cacheBytes;
    this.patience = filletSeconds * 1000;
  }
  // The tasks that would have to run.
  missing(tasks: CadTask[]) {
    return tasks.filter((task) => !this.cache.has(task.key));
  }
  // A kept result, or one computed outside the pool to keep.
  kept(key: string) {
    return this.cache.get(key);
  }
  keep(result: TaskResult) {
    this.store(result);
    return result;
  }
  private store(result: TaskResult) {
    this.cache.delete(result.key);
    this.cache.set(result.key, result);
    this.cached += resultBytes(result);
    for (const [key, old] of this.cache) {
      if (this.cached <= this.limit || key === result.key) break;
      this.cache.delete(key);
      this.cached -= resultBytes(old);
    }
  }
  private release(slot: Slot) {
    clearTimeout(slot.timer);
    slot.worker.onmessage = slot.worker.onerror = null;
    slot.worker.terminate();
    this.slots = this.slots.filter((other) => other !== slot);
  }
  private attach(): Slot {
    const slot: Slot = { worker: this.factory() };
    slot.worker.onmessage = ({ data }) => {
      const job = slot.job;
      if (!job || data.id !== job.id) return;
      slot.job = undefined;
      clearTimeout(slot.timer);
      if (data.result) {
        const names = [...new Set(job.task.pieces.map((piece) => piece.name))];
        const where =
          names.length > 3
            ? `${names.slice(0, 3).join(', ')} and ${names.length - 3} more`
            : names.join(', ');
        const result: TaskResult = job.stalled
          ? {
              ...data.result,
              filleted: job.stalled.flatMap((fillet) => fillet.edges),
              warnings: [
                ...data.result.warnings,
                ...job.stalled.map(
                  (fillet) =>
                    `${fillet.name}: rounding with radius ${fillet.radius} at ${where} did not finish and was left out. Reduce the radius or reselect the edges.`,
                ),
              ],
            }
          : data.result;
        this.store(result);
        job.resolve(result);
      } else {
        // A failed task may leave its kernel in an unknown state.
        this.release(slot);
        job.reject(
          Object.assign(new Error(data.error ?? 'The CAD task failed.'), { planFailure: !!data.planFailure }),
        );
      }
      this.dispatch();
    };
    slot.worker.onerror = (event) => {
      const job = slot.job;
      slot.job = undefined;
      this.release(slot);
      job?.reject(new Error(event.message || 'A CAD worker stopped unexpectedly.'));
      this.dispatch();
    };
    this.slots.push(slot);
    return slot;
  }
  private dispatch() {
    while (this.queue.length) {
      let slot = this.slots.find((candidate) => !candidate.job);
      if (!slot && this.slots.length < this.size) {
        try {
          slot = this.attach();
        } catch (error) {
          const failure = error instanceof Error ? error : new Error(String(error));
          if (this.slots.length) return;
          this.unavailable = true;
          for (const job of this.queue.splice(0)) job.reject(failure);
          return;
        }
      }
      if (!slot) return;
      const job = this.queue.shift()!;
      slot.job = job;
      const busy = slot;
      if (job.task.fillets.length)
        slot.timer = setTimeout(() => {
          if (busy.job !== job) return;
          busy.job = undefined;
          this.release(busy);
          this.queue.unshift({
            ...job,
            id: ++this.sequence,
            task: { ...job.task, fillets: [] },
            stalled: job.task.fillets,
          });
          this.dispatch();
        }, this.patience);
      try {
        slot.worker.postMessage({ id: job.id, task: job.task });
      } catch (error) {
        slot.job = undefined;
        this.release(slot);
        job.reject(error instanceof Error ? error : new Error(String(error)));
      }
    }
  }
  private one(task: CadTask): Promise<TaskResult> {
    const known = this.cache.get(task.key);
    if (known) {
      // Mark as recently used.
      this.cache.delete(task.key);
      this.cache.set(task.key, known);
      return Promise.resolve(known);
    }
    const waiting = this.pending.get(task.key);
    if (waiting) return waiting;
    const pending: Promise<TaskResult> = new Promise<TaskResult>((resolve, reject) => {
      this.queue.push({ task, id: ++this.sequence, resolve, reject });
    }).finally(() => {
      if (this.pending.get(task.key) === pending) this.pending.delete(task.key);
    });
    this.pending.set(task.key, pending);
    return pending;
  }
  // Results come back in task order. `done` counts completed tasks.
  async run(tasks: CadTask[], done: (completed: number) => void = () => {}): Promise<TaskResult[]> {
    let completed = 0;
    const all = tasks.map((task) =>
      this.one(task).then((result) => {
        done(++completed);
        return result;
      }),
    );
    // Start the largest unions first so that no worker ends on one alone.
    const weight = (job: Job) => job.task.pieces.reduce((sum, piece) => sum + piece.law.length, 0);
    this.queue.sort((a, b) => b.task.pieces.length - a.task.pieces.length || weight(b) - weight(a));
    this.dispatch();
    // Wait for every task so that no rejection is left unobserved.
    const settled = await Promise.allSettled(all);
    const failed = settled.find((entry) => entry.status === 'rejected');
    if (failed) throw (failed as PromiseRejectedResult).reason;
    return settled.map((entry) => (entry as PromiseFulfilledResult<TaskResult>).value);
  }
  // Drop the tasks no worker has started. Running ones finish and are kept,
  // because the next build usually asks for most of them again.
  cancel() {
    for (const job of this.queue.splice(0)) {
      // A build that starts right now must queue this task again.
      this.pending.delete(job.task.key);
      job.reject(new CadCancelled('Superseded by a newer build.'));
    }
  }
  clear() {
    this.cache.clear();
    this.cached = 0;
  }
  dispose() {
    this.cancel();
    for (const slot of [...this.slots]) {
      const job = slot.job;
      this.release(slot);
      job?.reject(new CadCancelled('The CAD workers were stopped.'));
    }
    this.clear();
  }
}
