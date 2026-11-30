# Security & Privacy Policy

## Privacy First

**Hinge AI Wingman** runs locally on your machine against your own Android emulator and LLM API credentials. To protect user privacy:
- `.env`, `personas/*.json` (except `personas/example.json`), `matches/`, `people/`, `debug/`, `*.png`, and `*_coords.json` are excluded in `.gitignore`.
- Never share `debug/`, `matches/`, or unredacted `personas/*.json` files in GitHub issues or pull requests.

## Responsible Disclosure

If you find a security issue in the codebase (for example, accidental credential logging, unsafe shell/path handling, or privacy leaks in tracked files), please open a private report or security advisory via [GitHub Security Advisories](https://github.com/omnivo/hinge-ai-wingman/security) rather than posting exploit details publicly.

## Terms of Service Notice

This project automates a third-party mobile app for educational and AI-engineering research only. Do not use it to harass, spam, or run multi-account automation.
