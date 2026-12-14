#!/bin/sh
# Forward each published node port from this container's own address to the node, which
# listens on 127.0.0.1 only. The forwarded connections come from 127.0.0.2, so that a
# partition rule on the nodes' own traffic (source 127.0.0.1) leaves the tests' alone.
set -eu
address=$(hostname -i | awk '{print $1}')
for port in $NODE_PORTS; do
    socat "TCP-LISTEN:${port},bind=${address},fork,reuseaddr" \
          "TCP:127.0.0.1:${port},bind=127.0.0.2" &
done
wait
