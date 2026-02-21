#!/bin/bash
# PythonAnywhere Deployment Script
# Run this in your PythonAnywhere Bash console

echo "Starting deployment..."

# Install new dependency
echo "Installing python-docx..."
pip3.10 install --user python-docx

# Run migration
echo "Running database migration..."
cd ~/balleceronaldo.pythonanywhere.com
export FLASK_APP=run.py
python3.10 migrate.py

echo "Deployment complete!"
echo "Now go to the Web tab and click 'Reload' button"
