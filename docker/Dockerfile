# gem5's own CI image plus what debugging and tiny guest disks need.
FROM ghcr.io/gem5/ubuntu-24.04_all-dependencies:latest
RUN apt-get update && apt-get install -y --no-install-recommends gdb busybox-static e2fsprogs && rm -rf /var/lib/apt/lists/*
