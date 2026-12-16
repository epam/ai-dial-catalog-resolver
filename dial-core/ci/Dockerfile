# Core with the CI settings and seed config baked in. A bind mount would not
# work under Docker-in-Docker: the daemon cannot see the job's files, but it
# does receive the build context. `rendered/` is written by prepare.sh.
ARG CORE_VERSION
FROM ghcr.io/epam/ai-dial-core:${CORE_VERSION}
COPY rendered/ /opt/settings/
COPY config/ /opt/config/
