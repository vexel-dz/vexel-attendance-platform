// Local in-browser face pipeline (WASM via onnxruntime-web).
// The ONNX models are bundled inside the frontend image under /models -
// never fetched from a CDN. If a model file is missing the UI degrades to
// camera preview only instead of failing.

import * as ort from "onnxruntime-web";

const EMBEDDER_URL = "/models/face_embedding.onnx";

let embedder: ort.InferenceSession | null = null;

export async function loadModels(): Promise<boolean> {
  try {
    embedder = await ort.InferenceSession.create(EMBEDDER_URL, {
      executionProviders: ["wasm"],
    });
    return true;
  } catch {
    embedder = null;
    return false;
  }
}

export function modelsAvailable(): boolean {
  return embedder !== null;
}

const MEAN = [0.485, 0.456, 0.406];
const STD = [0.229, 0.224, 0.225];

/** Run the local embedding model on one video frame (112x112 RGB, CHW). */
export async function embedFace(video: HTMLVideoElement): Promise<number[]> {
  if (!embedder) throw new Error("model_unavailable");
  const canvas = document.createElement("canvas");
  canvas.width = 112;
  canvas.height = 112;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas_unavailable");
  ctx.drawImage(video, 0, 0, 112, 112);
  const { data } = ctx.getImageData(0, 0, 112, 112);

  const size = 112 * 112;
  const tensor = new Float32Array(3 * size);
  for (let i = 0; i < size; i++) {
    tensor[i] = (data[i * 4] / 255 - MEAN[0]) / STD[0];
    tensor[size + i] = (data[i * 4 + 1] / 255 - MEAN[1]) / STD[1];
    tensor[2 * size + i] = (data[i * 4 + 2] / 255 - MEAN[2]) / STD[2];
  }
  const input = new ort.Tensor("float32", tensor, [1, 3, 112, 112]);
  const output = await embedder.run({ [embedder.inputNames[0]]: input });
  return Array.from(output[embedder.outputNames[0]].data as Float32Array);
}

/**
 * Basic liveness: requires visible frame-to-frame motion over a short window,
 * which rejects a static printed photo held in front of the camera.
 * It is a heuristic, not a trained anti-spoofing model - documented as such.
 */
export async function livenessCheck(video: HTMLVideoElement, durationMs = 1500): Promise<boolean> {
  const canvas = document.createElement("canvas");
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext("2d");
  if (!ctx) return false;

  const sample = (): Uint8ClampedArray => {
    ctx.drawImage(video, 0, 0, 64, 64);
    return ctx.getImageData(0, 0, 64, 64).data;
  };

  const first = sample();
  await new Promise((resolve) => setTimeout(resolve, durationMs));
  const second = sample();

  let diff = 0;
  for (let i = 0; i < first.length; i += 4) {
    diff += Math.abs(first[i] - second[i]);
  }
  const mean = diff / (first.length / 4);
  return mean > 2.5;
}

export function cosineSimilarity(a: number[], b: number[]): number {
  let dot = 0;
  let normA = 0;
  let normB = 0;
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    dot += a[i] * b[i];
    normA += a[i] * a[i];
    normB += b[i] * b[i];
  }
  const denom = Math.sqrt(normA) * Math.sqrt(normB);
  return denom === 0 ? 0 : dot / denom;
}
