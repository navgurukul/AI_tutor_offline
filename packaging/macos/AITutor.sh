#!/bin/sh
# The app's main executable: runs the launcher on the Python inside the bundle, as Windows'
# shortcut runs pythonw.exe aitutor_launcher.py. exec, so the launcher is the app's process.
app="$(cd "$(dirname "$0")/../Resources/app" && pwd)"
exec "$app/python/bin/python3" "$app/launcher/aitutor_launcher.py" "$@"
