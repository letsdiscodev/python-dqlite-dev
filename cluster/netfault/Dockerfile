# Firewall helper for the netfault cluster: iptables, nothing else. One runs inside each
# node's network namespace (see docker-compose.netfault.yml).
FROM alpine:3.22
RUN apk add --no-cache iptables
CMD ["sleep", "infinity"]
