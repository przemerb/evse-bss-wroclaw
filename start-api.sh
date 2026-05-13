#!/bin/bash
# Start backend API
cd "$(dirname "$0")"
.venv/bin/python -m backend.api
