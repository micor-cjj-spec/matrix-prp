"""Fixed installation entrypoint; no argument, environment or path from a request."""
import sys
sys.path.insert(0, "/opt/matrix-prp-remote-host-v1")
from host_controller import main
if __name__ == "__main__":
    main()
