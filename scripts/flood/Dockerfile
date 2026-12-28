# The stand-in server of `make flood`, and the computers around it: a real Docker of its own, the
# firewall, SSH, and what the strangers and the casa need to talk to it.
FROM docker.io/library/docker:29-dind
RUN apk add --no-cache nftables openssh-server python3 iproute2 \
    && ssh-keygen -A
COPY *.py /flood/
