"""Print a development token.

    uv run python -m app.security mina --role member
    uv run python -m app.security sana --role manager
    uv run python -m app.security ren  --role manager --tenant seoulbird

Whoever can run this can be anyone, which is fine on a laptop: it needs
JWT_SECRET, the same as forging a token would.
"""

from __future__ import annotations

import argparse

from app.security.principal import Principal
from app.security.tokens import ROLES, issue

if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m app.security")
    parser.add_argument("user")
    parser.add_argument("--role", choices=ROLES, default="member")
    parser.add_argument("--tenant", default="banchan")
    args = parser.parse_args()
    print(issue(Principal(args.tenant, args.user, args.role)))
