# AWS Emulator for local development and CI (TWO-69): SQS, Scheduler and SSM without an
# AWS account. AWS publishes no image, only this recipe (docs: «Getting started with
# Docker»), so the repository builds it: `just up`.
#
# The version and the package's SHA-256 are pinned, as the cooldown of the other
# dependencies asks: 1.0.498 is the last release before 2026-11-18. The signature of the
# package was checked against the key whose fingerprint AWS documents (98BC F336 A3BE
# 53B7 34E9 67C5 2E5B F49B D940 F624) when the pin was chosen. Update both lines
# together: `curl -fsSL <url>.sig` and `gpg --verify`, then `sha256sum`.
FROM public.ecr.aws/amazonlinux/amazonlinux:2023-minimal@sha256:def78a1e7b7c3dc3e6a840ec5b70c94dddcb97099117ae1ba34dc7a39b8ba61d
ADD --checksum=sha256:df82916496908f4217a13e47609492fa3c53a53e9ff88041c58f53ef67dc8548 \
    https://downloads.aws.com/aws-emulator/packages/aws-emulator/LTS/aws-emulator-1.0.498-1-x86_64.rpm \
    /tmp/aws-emulator.rpm
RUN rpm -i /tmp/aws-emulator.rpm && rm /tmp/aws-emulator.rpm \
    && mkdir -p /home/emulator && chown 1000 /home/emulator
USER 1000
# Telemetry off by default (docs: «Telemetry in AWS Emulator»); inside the container
# the emulator must listen on every address for Docker to forward its port.
ENV HOME=/home/emulator EMULATOR_BIND_ADDRESS=0.0.0.0 EMULATOR_TELEMETRY=off
ENTRYPOINT ["aws-emulator", "--telemetry", "off"]
