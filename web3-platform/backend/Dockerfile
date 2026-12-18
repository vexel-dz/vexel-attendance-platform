# Build stage
FROM rust:1-bookworm AS build
WORKDIR /src

# Cache dependency compilation separately from app code.
COPY Cargo.toml ./
RUN mkdir src && echo 'fn main() {}' > src/main.rs && cargo build --release && rm -rf src

COPY migrations ./migrations
COPY src ./src
RUN cargo build --release

# Runtime stage
FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/target/release/attendance-backend /usr/local/bin/attendance-backend
WORKDIR /data
EXPOSE 3000
CMD ["attendance-backend"]
