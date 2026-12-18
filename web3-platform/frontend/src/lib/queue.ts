// Resilient offline sync queue for punches (IndexedDB).
// A punch is queued when the LAN backend is unreachable and replayed as soon
// as it is back - biometric check-ins are never lost on a network blip.

export type QueuedPunch = {
  id?: number;
  employee_code: string;
  direction?: "in" | "out";
  at: string;
};

const DB_NAME = "vexel-queue";
const STORE = "punches";
const DB_VERSION = 1;

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function enqueuePunch(punch: QueuedPunch): Promise<void> {
  const db = await openDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).add(punch);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}

export async function pendingCount(): Promise<number> {
  const db = await openDb();
  const count = await new Promise<number>((resolve, reject) => {
    const tx = db.transaction(STORE, "readonly");
    const request = tx.objectStore(STORE).count();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  db.close();
  return count;
}

/**
 * Replay queued punches. `send` returns true when the backend accepted the
 * punch; rejected ones stay queued for a later attempt.
 */
export async function flushQueue(
  send: (punch: QueuedPunch) => Promise<boolean>
): Promise<number> {
  const db = await openDb();
  const items = await new Promise<QueuedPunch[]>((resolve, reject) => {
    const tx = db.transaction(STORE, "readonly");
    const request = tx.objectStore(STORE).getAll();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

  let sent = 0;
  for (const item of items) {
    try {
      if (await send(item)) {
        await new Promise<void>((resolve, reject) => {
          const tx = db.transaction(STORE, "readwrite");
          tx.objectStore(STORE).delete(item.id as number);
          tx.oncomplete = () => resolve();
          tx.onerror = () => reject(tx.error);
        });
        sent += 1;
      }
    } catch {
      break; // backend still unreachable - keep the rest queued
    }
  }
  db.close();
  return sent;
}
