"""Closed local store setup entrypoint; never exposed to SSH or network."""
import sys
sys.path.insert(0, "/opt/matrix-prp-remote-host-v1")
from host_ingress import main
if __name__ == "__main__":
    main()
