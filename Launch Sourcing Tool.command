#!/bin/bash
# Double-click this file in Finder to start the sourcing tool.
# It opens in your web browser. Close the Terminal window to stop it.
cd "$(dirname "$0")"
echo "Starting the Candidate Sourcing tool..."
echo "Your browser will open shortly. Keep this window open while using it."
exec ./.venv/bin/streamlit run app.py
