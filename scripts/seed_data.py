#!/usr/bin/env python3
"""
Seed data script for FoodGuard.
Creates initial roles, restaurants, menu items, ingredient detection mappings,
customer profiles, delivery partner profiles, and initial test orders.

Generates `seed_credentials.md` locally in project root.
"""
import sys
import os
import shutil
import secrets
import string
from pathlib import Path
from decimal import Decimal

# Ensure project root is on sys.path
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.session import engine, SessionLocal, Base
from backend.models.entities import (
    User, CustomerProfile, Restaurant, RestaurantStaff,
    DeliveryPartnerProfile, MenuItem, MenuItemDetectionMapping,
    CustomerAddress, Order, OrderItem, OrderStatusHistory,
    ApplicationSetting
)
from backend.models.enums import UserRole, OrderStatus
from backend.core.security import get_password_hash
from backend.core.config import settings
from backend.services import settings_service

# The catalogue lives in backend/services/demo_catalog.py, because the
# 24-hour demo refresh restores menus from the same definition and two copies
# would drift.
from backend.services.demo_catalog import (
    PRIMARY_DETECTION_CLASS,
    RESTAURANT_CONFIGS,
    mapping_rules,
)


def generate_strong_password(length: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    # Ensure at least one lower, upper, digit, special
    return (
        secrets.choice(string.ascii_lowercase) +
        secrets.choice(string.ascii_uppercase) +
        secrets.choice(string.digits) +
        secrets.choice("!@#$%^&*") +
        "".join(secrets.choice(alphabet) for _ in range(length - 4))
    )

def copy_menu_image(src_filename: str) -> str:
    src_path = ROOT_DIR / "data" / "mega-project-display-data" / src_filename
    dst_dir = settings.MENU_IMAGES_DIR
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst_path = dst_dir / src_filename
    if src_path.exists():
        shutil.copy2(src_path, dst_path)
        return f"/api/storage/menu/{src_filename}"
    return "/placeholder-food.jpg"

def seed(deterministic: bool = False):
    print("Initializing database schema...")
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    credentials = []

    try:
        # Check if users already seeded
        existing_admin = db.query(User).filter(User.email == "admin@foodguard.local").first()
        if existing_admin:
            print("Database already contains seed data. Skipping re-seed.")
            return

        print("Seeding Users and Roles...")

        # 1. Admin
        admin_pwd = "AdminSecurePass!2026" if deterministic else generate_strong_password()
        admin_user = User(
            email="admin@foodguard.local",
            password_hash=get_password_hash(admin_pwd),
            role=UserRole.ADMIN.value,
            full_name="FoodGuard Administrator",
            phone="+91-9800000000"
        )
        db.add(admin_user)
        credentials.append({
            "role": "ADMIN",
            "name": "FoodGuard Administrator",
            "email": "admin@foodguard.local",
            "password": admin_pwd,
            "route": "/admin"
        })

        # 2. Customers
        customer_data = [
            ("Customer One", "customer1@foodguard.local", "+91-9811111111", "Flat 402, Sunshine Heights, Bandra West"),
            ("Customer Two", "customer2@foodguard.local", "+91-9822222222", "Row House 12, Palm Meadows, Powai"),
            ("Customer Three", "customer3@foodguard.local", "+91-9833333333", "Apt 9B, Sea View Towers, Worli")
        ]
        customers = []
        for name, email, phone, addr_str in customer_data:
            pwd = f"{name.replace(' ', '')}Pass!2026" if deterministic else generate_strong_password()
            user = User(
                email=email,
                password_hash=get_password_hash(pwd),
                role=UserRole.CUSTOMER.value,
                full_name=name,
                phone=phone
            )
            db.add(user)
            db.flush()
            cust_prof = CustomerProfile(user_id=user.id)
            db.add(cust_prof)
            db.flush()
            address = CustomerAddress(
                customer_id=cust_prof.id,
                address_line=addr_str,
                city="Mumbai",
                postal_code="400050",
                landmark="Near Metro Station",
                is_default=True
            )
            db.add(address)
            customers.append((user, cust_prof, address))
            credentials.append({
                "role": "CUSTOMER",
                "name": name,
                "email": email,
                "password": pwd,
                "route": "/customer"
            })

        # 3. Delivery Partners
        delivery_data = [
            ("Delivery Partner One", "delivery1@foodguard.local", "+91-9711111111", "Motorcycle"),
            ("Delivery Partner Two", "delivery2@foodguard.local", "+91-9722222222", "Electric Scooter"),
            ("Delivery Partner Three", "delivery3@foodguard.local", "+91-9733333333", "Motorcycle")
        ]
        couriers = []
        for name, email, phone, v_type in delivery_data:
            pwd = f"DeliveryPass!2026_{phone[-4:]}" if deterministic else generate_strong_password()
            user = User(
                email=email,
                password_hash=get_password_hash(pwd),
                role=UserRole.DELIVERY_PARTNER.value,
                full_name=name,
                phone=phone
            )
            db.add(user)
            db.flush()
            deliv_prof = DeliveryPartnerProfile(user_id=user.id, vehicle_type=v_type, is_available=True)
            db.add(deliv_prof)
            couriers.append((user, deliv_prof))
            credentials.append({
                "role": "DELIVERY_PARTNER",
                "name": name,
                "email": email,
                "password": pwd,
                "route": "/delivery"
            })

        # 4. Restaurants and Staff
        restaurant_configs = RESTAURANT_CONFIGS

        restaurants = []
        for rc in restaurant_configs:
            pwd = f"{rc['name'].replace(' ', '')}Pass!2026" if deterministic else generate_strong_password()
            staff_user = User(
                email=rc["email"],
                password_hash=get_password_hash(pwd),
                role=UserRole.RESTAURANT.value,
                full_name=f"{rc['name']} Manager",
                phone=rc["phone"]
            )
            db.add(staff_user)
            db.flush()

            restaurant = Restaurant(
                name=rc["name"],
                description=f"Authentic {rc['cuisine']} prepared fresh with premium quality ingredients.",
                cuisine_type=rc["cuisine"],
                address=rc["address"],
                rating=rc["rating"],
                image_url=copy_menu_image(rc["menu"][0][4]),
                is_active=True
            )
            db.add(restaurant)
            db.flush()

            staff = RestaurantStaff(user_id=staff_user.id, restaurant_id=restaurant.id)
            db.add(staff)

            credentials.append({
                "role": "RESTAURANT",
                "name": rc["name"],
                "email": rc["email"],
                "password": pwd,
                "route": "/restaurant"
            })

            # Seed Menu Items & Ingredient Mappings
            for item_name, desc, price, cat, img_file, mappings in rc["menu"]:
                img_url = copy_menu_image(img_file)
                menu_item = MenuItem(
                    restaurant_id=restaurant.id,
                    name=item_name,
                    description=desc,
                    price=price,
                    category=cat,
                    image_url=img_url,
                    is_available=True,
                    is_archived=False
                )
                db.add(menu_item)
                db.flush()

                primary_class = PRIMARY_DETECTION_CLASS.get(item_name)
                for ing_class, min_count in mappings:
                    is_primary = (ing_class == primary_class)
                    measurement, is_removable = mapping_rules(ing_class, is_primary)
                    detection_mapping = MenuItemDetectionMapping(
                        menu_item_id=menu_item.id,
                        expected_ingredient_or_class=ing_class,
                        detector_model="ingredients_detect",
                        min_expected_count=min_count if measurement == "COUNTED" else 1,
                        measurement=measurement,
                        is_primary=is_primary,
                        is_removable=is_removable,
                        notes=f"Detected class: {ing_class}"
                    )
                    db.add(detection_mapping)

            restaurants.append(restaurant)

        # 5. Default Application Settings
        #    Every key the admin Settings tab can edit, seeded from the single
        #    source of truth in settings_service.DEFAULTS so the two can never
        #    drift apart.
        for key, value in settings_service.DEFAULTS.items():
            db.add(ApplicationSetting(setting_key=key, setting_value={"value": value}))
        print(f"Seeded {len(settings_service.DEFAULTS)} application settings.")

        db.commit()
        print("Database seeded successfully!")

        # Write the seed credentials file, if we are allowed to.
        #
        # This is a developer convenience, not part of seeding, and it must
        # never be able to fail the seed -- which is exactly what it did on
        # the first hosted deployment. The container runs as an unprivileged
        # user while /app is owned by root, so the write raised
        # PermissionError AFTER the commit above had already succeeded. The
        # seed was therefore complete, but the exception propagated, the
        # entrypoint died under `set -e`, and the container restarted into a
        # database that now had an admin row -- so seed() skipped itself and
        # the deployment came up looking subtly half-finished.
        #
        # It deliberately does NOT fall back to STORAGE_DIR. That directory
        # is served over HTTP (/api/storage/menu/... is public), and a file
        # of plaintext passwords does not belong anywhere inside it.
        cred_file_path = ROOT_DIR / "seed_credentials.md"
        try:
            _write_credentials_file(cred_file_path, credentials)
            print(f"Credentials written to {cred_file_path}")
        except OSError as exc:
            print(
                f"Could not write {cred_file_path} ({exc}); continuing. "
                "The seed itself is committed and complete. This is expected "
                "in a container, where the application directory is read-only."
            )

    except Exception as e:
        db.rollback()
        print(f"Error during seeding: {e}")
        raise e
    finally:
        db.close()


def _write_credentials_file(cred_file_path, credentials) -> None:
    """Write the local-development credentials table. Never called for its
    return value -- see the caller for why its failure must not be fatal."""
    with open(cred_file_path, "w", encoding="utf-8") as f:
        f.write("# FoodGuard Seed Credentials (CONFIDENTIAL - LOCAL USE ONLY)\n\n")
        f.write("> [!CAUTION]\n")
        f.write("> These credentials are for local development and verification testing.\n")
        f.write("> This file is strictly excluded from version control.\n\n")
        f.write("| Role | Account Display Name | Login Email | Initial Password | Login Route |\n")
        f.write("| :--- | :--- | :--- | :--- | :--- |\n")
        for c in credentials:
            f.write(f"| {c['role']} | {c['name']} | `{c['email']}` | `{c['password']}` | `{c['route']}` |\n")
        f.write("\nTotal initial accounts: 10.\n")

def reset_database() -> None:
    """Drop every table and delete stored evidence.

    Destructive and deliberate. The complaint redesign adds columns to existing
    tables, and this project has no migration tool -- create_all() only creates
    tables that are missing, it never alters one. So a schema change means a
    rebuild.

    Menu images are left alone; they are re-copied from the sample set on seed.
    """
    print("Dropping all tables...")
    Base.metadata.drop_all(bind=engine)

    evidence_dir = settings.EVIDENCE_DIR
    if evidence_dir.exists():
        removed = 0
        for path in sorted(evidence_dir.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
                removed += 1
            elif path.is_dir():
                path.rmdir()
        print(f"Removed {removed} stored evidence file(s).")

    settings_service.invalidate_cache()
    print("Reset complete.")


if __name__ == "__main__":
    is_det = "--deterministic" in sys.argv

    if "--reset" in sys.argv:
        confirm = input(
            "This deletes ALL orders, complaints and evidence photos. Type 'reset' to continue: "
        )
        if confirm.strip().lower() != "reset":
            print("Aborted.")
            sys.exit(1)
        reset_database()

    seed(deterministic=is_det)
