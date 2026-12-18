# Standalone USB fingerprint bridge for legacy scanners.
# Streams raw HID reports over WebSocket (ws://host:8765) to the browser.
FROM rust:1-bookworm AS build
WORKDIR /src

RUN apt-get update \
    && apt-get install -y --no-install-recommends libudev-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY Cargo.toml ./
RUN mkdir src && echo 'fn main() {}' > src/main.rs && cargo build --release && rm -rf src

COPY src ./src
RUN cargo build --release

FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends libudev1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/target/release/usb-bridge /usr/local/bin/usb-bridge
EXPOSE 8765
CMD ["usb-bridge"]
