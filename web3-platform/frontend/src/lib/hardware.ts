// Universal plug-and-play hardware layer.
// Detects what THIS browser can talk to and switches the kiosk UI accordingly:
//   - camera          -> getUserMedia
//   - fingerprint     -> WebAuthn (USB FIDO2 keys, Windows Hello, Touch ID)
//   - USB/HID readers -> WebUSB / WebHID
// No drivers, no dedicated terminal: any browser on the LAN works.

export type HardwareReport = {
  secureContext: boolean;
  camera: boolean;
  webAuthn: boolean;
  platformAuthenticator: boolean;
  webUsb: boolean;
  webHid: boolean;
};

export async function detectHardware(): Promise<HardwareReport> {
  const webAuthn = typeof window !== "undefined" && "PublicKeyCredential" in window;
  let platformAuthenticator = false;
  if (webAuthn && PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable) {
    try {
      platformAuthenticator = await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
    } catch {
      platformAuthenticator = false;
    }
  }
  return {
    secureContext: window.isSecureContext,
    camera: !!navigator.mediaDevices?.getUserMedia,
    webAuthn,
    platformAuthenticator,
    webUsb: "usb" in navigator,
    webHid: "hid" in navigator,
  };
}

export async function startCamera(video: HTMLVideoElement): Promise<MediaStream> {
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
    audio: false,
  });
  video.srcObject = stream;
  await video.play();
  return stream;
}

export function stopCamera(stream: MediaStream | null): void {
  stream?.getTracks().forEach((track) => track.stop());
}

function toBase64Url(bytes: Uint8Array): string {
  let binary = "";
  bytes.forEach((b) => {
    binary += String.fromCharCode(b);
  });
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** WebAuthn registration - works with USB FIDO2 fingerprint keys, Windows Hello, Touch ID. */
export async function registerFingerprint(userName: string): Promise<string> {
  if (!("PublicKeyCredential" in window)) throw new Error("webauthn_unavailable");
  const credential = (await navigator.credentials.create({
    publicKey: {
      challenge: crypto.getRandomValues(new Uint8Array(32)),
      rp: { name: "Vexel Attendance", id: window.location.hostname },
      user: {
        id: crypto.getRandomValues(new Uint8Array(16)),
        name: userName,
        displayName: userName,
      },
      pubKeyCredParams: [
        { type: "public-key", alg: -7 },
        { type: "public-key", alg: -257 },
      ],
      authenticatorSelection: { userVerification: "required", residentKey: "preferred" },
      timeout: 60_000,
      attestation: "none",
    },
  })) as PublicKeyCredential | null;
  if (!credential) throw new Error("no_credential");
  return toBase64Url(new Uint8Array(credential.rawId));
}

type HidLike = {
  getDevices(): Promise<{ vendorId: number; productId: number; productName?: string }[]>;
  requestDevice(options: { filters: { vendorId?: number }[] }): Promise<unknown>;
};

type UsbLike = {
  getDevices(): Promise<unknown[]>;
  requestDevice(options: { filters: { classCode?: number }[] }): Promise<unknown>;
};

/** List already-granted HID/WebUSB devices (permission prompts stay user-driven). */
export async function listUsbDevices(): Promise<{ hid: string[]; usb: number }> {
  const result: { hid: string[]; usb: number } = { hid: [], usb: 0 };
  const hid = (navigator as unknown as { hid?: HidLike }).hid;
  if (hid) {
    const devices = await hid.getDevices();
    result.hid = devices.map(
      (d) => `${d.productName ?? "HID device"} (${d.vendorId.toString(16)}:${d.productId.toString(16)})`,
    );
  }
  const usb = (navigator as unknown as { usb?: UsbLike }).usb;
  if (usb) result.usb = (await usb.getDevices()).length;
  return result;
}

/** Connect the optional local USB bridge (legacy scanners) over WebSocket. */
export function connectUsbBridge(onTemplate: (hexTemplate: string) => void): () => void {
  const socket = new WebSocket(`ws://${window.location.hostname}:8765`);
  socket.onmessage = (event) => {
    if (typeof event.data === "string" && event.data.trim()) onTemplate(event.data.trim());
  };
  return () => socket.close();
}
