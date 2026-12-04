"""Provision the first production farm and administrator from a trusted shell."""

import argparse
from getpass import getpass

from sqlalchemy import select

from .config import settings
from .core.security import hash_password
from .database import SessionLocal
from .models import Farm, User


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--farm", required=True)
    parser.add_argument("--location", required=True)
    parser.add_argument("--area-ha", required=True, type=float)
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()

    if not settings.is_production or settings.DEMO_MODE:
        parser.error("Run this command in production with demo mode disabled.")
    if not 0 < args.area_ha < float("inf"):
        parser.error("Farm area must be a positive finite number.")
    password = getpass("Administrator password: ")
    if not 16 <= len(password.encode("utf-8")) <= 72:
        parser.error("Use a password between 16 and 72 UTF-8 bytes.")
    if password != getpass("Confirm password: "):
        parser.error("Passwords do not match.")

    with SessionLocal.begin() as db:
        if db.scalar(select(User.id).limit(1)) is not None or db.scalar(select(Farm.id).limit(1)) is not None:
            parser.error("Initial provisioning requires an empty farm and user database.")
        farm = Farm(name=args.farm, location=args.location, total_area_ha=args.area_ha,
                    pond_count=0, water_source="", power_backup="")
        db.add(farm)
        db.flush()
        db.add(User(username=args.username, email=args.email, hashed_password=hash_password(password),
                    full_name=args.username, role="ADMIN", farm_id=farm.id, is_platform_admin=False))
    print("Initial farm administrator created.")


if __name__ == "__main__":
    main()
