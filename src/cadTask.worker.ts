import { getCadKernel } from './cadKernel';
import { runCadTask } from './cadTask';
import type { CadTaskReply, CadTaskRequest } from './cadPool';

self.onmessage = async ({ data }: MessageEvent<CadTaskRequest>) => {
  let reply: CadTaskReply;
  try {
    const result = runCadTask(await getCadKernel(), data.task);
    reply = { id: data.id, result };
  } catch (error) {
    reply = {
      id: data.id,
      error: error instanceof Error ? error.message : 'The CAD task failed.',
      planFailure: !!(error as { planFailure?: boolean })?.planFailure,
    };
  }
  const result = reply.result;
  self.postMessage(reply, {
    transfer: result
      ? [
          result.positions.buffer,
          result.normals.buffer,
          result.indices.buffer,
          result.faceRanges.buffer,
          ...result.edges.map((edge) => edge.positions.buffer),
        ]
      : [],
  });
};
