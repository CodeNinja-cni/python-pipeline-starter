#!/bin/bash
# Run the CivicPulse pipeline from the repo root, wherever this is called from.
set -e
cd "$(dirname "$0")"
echo "Starting CivicPulse pipeline..."
"${PYTHON:-python3}" pipeline.py "$@"
echo "Pipeline completed successfully!"
