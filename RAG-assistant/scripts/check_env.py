"""Check the local environment. Usage: .venv\\Scripts\\python.exe scripts\\check_env.py [--download]"""

import sys

from rag_assistant.envcheck import main

if __name__ == "__main__":
    sys.exit(main())
