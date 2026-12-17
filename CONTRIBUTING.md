# Contributing

Thanks for helping. A few rules keep the integration safe for everyone who installs it.

## How changes get in
- Every pull request is read and approved by the maintainer before it is merged. Nothing is merged
  automatically, including dependency updates.
- Checks (tests and hassfest) run on pull requests only after the maintainer approves them for outside
  contributors.
- Keep pull requests small and focused. Changes that add dependencies, network hosts, GitHub Actions or
  workflow permissions need a clear reason in the description.

## Development
```bash
python3 -m venv .venv
.venv/bin/pip install pytest-homeassistant-custom-component beautifulsoup4
.venv/bin/pytest -q
```
Write the test first and watch it fail. Test data must be invented: never commit real account numbers,
usernames, bills or portal responses.

## Adding a co-op
1. Confirm it works with **Other Meridian portal** on a real account.
2. Add one line to `KNOWN_PORTALS` in `custom_components/meridian_portal/const.py`:
   key, display name, portal origin (`https://host`, no path) and the co-op's IANA time zone.
3. Move its row from "Reported" to "Confirmed" in the README, and update `tests/test_const.py`.
