# gem5's own CI image plus what debugging, guest programs and tiny guest disks need.
FROM ghcr.io/gem5/ubuntu-24.04_all-dependencies:latest
RUN apt-get update && apt-get install -y --no-install-recommends gdb-multiarch busybox-static e2fsprogs fakeroot \
    g++-aarch64-linux-gnu g++-riscv64-linux-gnu && rm -rf /var/lib/apt/lists/*
