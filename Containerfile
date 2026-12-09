FROM docker.io/library/ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential ca-certificates dbus-daemon debhelper gir1.2-webkit2-4.1 \
    libsixel-bin openssh-client openssh-server python3-gi python3-pil python3-xlib \
    xvfb xauth && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --shell /bin/sh tester && passwd -d tester && mkdir -p /run/sshd
WORKDIR /src
