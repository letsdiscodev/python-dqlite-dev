# The container that owns the cluster's network namespace (see docker-compose.yml).
# socat lets the host reach the nodes; iptables lets tests partition them.
FROM alpine:3.22
RUN apk add --no-cache iptables socat
COPY forward.sh /forward.sh
CMD ["/forward.sh"]
