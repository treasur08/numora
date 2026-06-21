#!/bin/bash

# Build/Setup Script for NUMORA Betting Bot (Render-compatible)

echo "=== NUMORA Build Script ==="

# Check if Python 3 is installed
if ! command -v python3 &> /dev/null; then
    echo "Error: python3 not found! Please install Python 3 first."
    exit 1
fi

# Render uses its own venv, but still upgrade pip
echo "Upgrading pip..."
pip install --upgrade pip

# Install requirements
echo "Installing dependencies from requirements.txt..."
pip install -r requirements.txt

echo ""
echo "=== Build completed successfully! ==="
