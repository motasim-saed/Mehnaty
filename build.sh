#!/usr/bin/env bash
# Exit on error
set -o errexit

# Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# Clean old static files if needed
rm -rf staticfiles/*

# Run migrations
python manage.py migrate --no-input

# Collect static files
python manage.py collectstatic --no-input