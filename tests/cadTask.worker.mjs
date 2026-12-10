import { parentPort } from 'node:worker_threads';
import initialize from 'replicad-opencascadejs';
import { runCadTask } from '../src/cadTask.ts';

const kernel = initialize({ print: () => {}, printErr: () => {} });
parentPort.on('message', async ({ id, task }) => {
  try {
    const result = runCadTask(await kernel, task);
    parentPort.postMessage({ id, result }, [
      result.positions.buffer,
      result.normals.buffer,
      result.indices.buffer,
      result.faceRanges.buffer,
      ...result.edges.map((edge) => edge.positions.buffer),
    ]);
  } catch (error) {
    parentPort.postMessage({ id, error: error.message, planFailure: !!error.planFailure });
  }
});
