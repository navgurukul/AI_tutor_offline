"""Local logging, analytics and prompt traces for the AI Tutor. See docs/telemetry/.

Everything is off unless the profile says `[telemetry] enabled = true`. The rest of the app calls
into this package only through one-line `# telemetry-hook` calls (docs/telemetry/REMOVAL.md).
"""
