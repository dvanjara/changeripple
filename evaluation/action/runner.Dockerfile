# A container that resembles a GitHub-hosted runner: Ubuntu, a normal user, and sudo without a password.
FROM ubuntu:24.04
RUN apt-get update -qq && apt-get install -y -qq git sudo curl ca-certificates xz-utils >/dev/null \
 && useradd -m runner && echo 'runner ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/runner
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
COPY --from=node:24-slim /usr/local/ /usr/local/
USER runner
WORKDIR /home/runner
