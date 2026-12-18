//! Local USB fingerprint bridge.
//!
//! Streams raw HID reports from a connected fingerprint scanner over
//! WebSocket (`ws://0.0.0.0:8765`) to the kiosk browser. The browser then
//! forwards the template to the backend.
//!
//! Notes:
//! - Works with readers that expose a plain HID report stream.
//! - Vendor SDKs (DigitalPersona, Futronic, SecuGen, ZKTeco) do the actual
//!   image -> template conversion in their own libraries; this bridge only
//!   transports the raw report bytes, which is why the vendor list below is
//!   a detection aid, not a driver implementation.
//! - Runs entirely on the LAN: no internet, no cloud matching.

use std::sync::Arc;

use anyhow::{Context, Result};
use futures_util::{SinkExt, StreamExt};
use hidapi::HidApi;
use tokio::sync::broadcast;
use tokio_tungstenite::tungstenite::Message;

/// Known fingerprint reader vendor IDs (detection only).
const KNOWN_VENDORS: &[(u16, &str)] = &[
    (0x05ba, "DigitalPersona / HID U.are.U"),
    (0x149f, "Futronic"),
    (0x1162, "SecuGen"),
    (0x1b55, "ZKTeco"),
    (0x2e8a, "Raspberry Pi (custom reader)"),
];

fn describe_device(info: &hidapi::DeviceInfo) -> Option<String> {
    let vendor = KNOWN_VENDORS
        .iter()
        .find(|(vid, _)| *vid == info.vendor_id())
        .map(|(_, name)| (*name).to_string());
    let looks_like_fingerprint = info
        .product_string()
        .map(|s| {
            let s = s.to_lowercase();
            s.contains("finger") || s.contains("biometric")
        })
        .unwrap_or(false);
    vendor.or_else(|| looks_like_fingerprint.then(|| "generic HID fingerprint".to_string()))
}

fn reader_thread(tx: broadcast::Sender<String>) -> Result<()> {
    let api = HidApi::new().context("hidapi init failed (needs /dev/bus/usb access)")?;

    let (device, label) = api
        .device_list()
        .filter_map(|info| describe_device(&info).map(|label| (info, label)))
        .find_map(|(info, label)| info.open_device(&api).ok().map(|device| (device, label)))
        .context("no fingerprint reader found on USB")?;

    tracing::info!("using reader: {label}");
    let mut buffer = vec![0u8; 64];
    loop {
        match device.read_timeout(&mut buffer, 250) {
            Ok(0) => continue,
            Ok(n) => {
                let report = hex_encode(&buffer[..n]);
                // Ignore subscribers going away - keep reading the device.
                let _ = tx.send(report);
            }
            Err(err) => return Err(err).context("reading HID report failed"),
        }
    }
}

fn hex_encode(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "info".into()),
        )
        .init();

    let (tx, _) = broadcast::channel::<String>(256);

    // hidapi is blocking: keep it on its own thread.
    {
        let tx = tx.clone();
        std::thread::spawn(move || {
            if let Err(err) = reader_thread(tx) {
                tracing::error!("reader stopped: {err:#}");
            }
        });
    }

    let listener = tokio::net::TcpListener::bind("0.0.0.0:8765").await?;
    tracing::info!("USB bridge WebSocket listening on ws://0.0.0.0:8765");

    loop {
        let (stream, peer) = listener.accept().await?;
        let tx = tx.clone();
        tokio::spawn(async move {
            let Ok(ws) = tokio_tungstenite::accept_async(stream).await else {
                return;
            };
            tracing::info!("browser connected from {peer}");
            let (mut sender, mut receiver) = ws.split();
            let mut rx = tx.subscribe();
            loop {
                tokio::select! {
                    report = rx.recv() => match report {
                        Ok(report) => {
                            if sender.send(Message::Text(report.into())).await.is_err() {
                                break;
                            }
                        }
                        Err(_) => break,
                    },
                    incoming = receiver.next() => {
                        if incoming.is_none() {
                            break;
                        }
                    }
                }
            }
        });
    }
}

#[allow(dead_code)]
fn _keep_arc(_: Arc<()>) {}
