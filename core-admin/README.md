# core-admin (Section 8 lab)

A stand-in for an internal bank service that must never be reachable from outside the bank's network. It has no
port on your machine; only containers on the compose network can reach it. In a cloud, the classic target of the
same attack is the instance metadata address `169.254.169.254`; Docker's default network cannot give a container
that address, so the lab uses this service instead. The key in `status.json` is a fake marker, not a secret.
