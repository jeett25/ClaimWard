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

# The detector class that stands for the whole dish, as opposed to one of its
# components. "Crispy Veg Burger" is represented by `burger`, not by `bun` or
# `lettuce`.
#
# This drives claim magnitude: a customer claiming the primary class is missing
# is claiming a whole item (MAJOR -> refundable), while claiming a component is
# claiming an ingredient (MINOR -> goodwill path). See
# docs/COMPLAINT_SYSTEM_DESIGN.md section 6.
PRIMARY_DETECTION_CLASS = {
    # Olive Kitchen
    "Paneer Tikka Platter": "paneer",
    "Special Veg Pulao": "pulao",
    "Crispy Veg Burger": "burger",
    "Authentic Royal Thali": "thali",
    "Gulab Jamun (2 Pcs)": "gulabjamun",
    "Fresh Garden Salad": "salad",
    # Urban Tiffin
    "Medu Vada Sambhar Combo": "Medu Vada",
    "Classic Hakka Noodles": "noodles",
    "Veggie Supreme Pizza": "pizza",
    "Creamy Penne Pasta": "pasta",
    "Kaju Katli (250g)": "kajukatli",
    "Double Cheese Burger": "burger",
    # Spice Garden
    "Dum Biryani Pulao": "pulao",
    "Farmhouse Pizza": "pizza",
    "Deluxe Maharani Thali": "thali",
    "Grilled Paneer Tikka": "paneer tikka",
    "Bengal Special Rasgulla": "rasgulla",
    "Crispy Hot Jalebi": "jalebi",
}

# Ingredients with no sensible count. The detector emits an arbitrary number of
# boxes for scattered or grated things, so counting them is noise -- these are
# checked for presence only. A dish's primary ingredient is always counted,
# whatever this set says, because a shortfall on it drives the refund.
UNCOUNTABLE_CLASSES = {
    "rice", "daal", "sambhar", "salad", "cheese", "curd",
    "spring onion", "cabbage", "lettuce", "cucumber", "carrot",
    "green peas", "capsicum", "onion", "tomato",
}

# Ingredients a customer may ask to leave out. The primary ingredient is never
# removable: a burger without its burger is not an order.
REMOVABLE_CLASSES = {
    "onion", "capsicum", "tomato", "cheese", "spring onion", "cabbage",
    "lettuce", "cucumber", "carrot", "green peas", "curd", "salad", "paneer",
}


def mapping_rules(ing_class: str, is_primary: bool) -> tuple[str, bool]:
    """(measurement, is_removable) for one seeded ingredient."""
    measurement = (
        "COUNTED"
        if is_primary or ing_class not in UNCOUNTABLE_CLASSES
        else "PRESENCE"
    )
    return measurement, (ing_class in REMOVABLE_CLASSES and not is_primary)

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
        restaurant_configs = [
            {
                "name": "Olive Kitchen",
                "email": "olive@foodguard.local",
                "phone": "+91-9611111111",
                "cuisine": "North Indian & Mughlai",
                "address": "Shop 14, Linking Road, Bandra West, Mumbai",
                "rating": Decimal("4.7"),
                "menu": [
                    ("Paneer Tikka Platter", "Marinated cottage cheese char-grilled with bell peppers and onions", Decimal("280.00"), "Starters", "paneer_tikka3.jpg", [("paneer", 2), ("capsicum", 2), ("onion", 2)]),
                    ("Special Veg Pulao", "Fragrant basmati rice cooked with fresh seasonal vegetables and garden peas", Decimal("220.00"), "Mains", "pulao2.jpg", [("rice", 1), ("pulao", 1), ("green peas", 1)]),
                    ("Crispy Veg Burger", "Wholesome potato and vegetable patty with crisp lettuce and ripe tomatoes", Decimal("160.00"), "Fast Food", "burger1.jpg", [("bun", 1), ("burger", 1), ("lettuce", 1), ("tomato", 1)]),
                    ("Authentic Royal Thali", "Grand platter with soft rotis, aromatic daal, spiced sabji, rice, and fresh salad", Decimal("350.00"), "Thalis", "thali1.jpg", [("thali", 1), ("roti", 2), ("daal", 1), ("rice", 1), ("salad", 1)]),
                    ("Gulab Jamun (2 Pcs)", "Traditional soft milk dumplings soaked in fragrant cardamom sugar syrup", Decimal("90.00"), "Desserts", "gulab_jamun.jpg", [("gulabjamun", 2)]),
                    ("Fresh Garden Salad", "Crisp sliced cucumbers, ripe tomatoes, and carrots seasoned with herbs", Decimal("120.00"), "Sides", "salad1.jpg", [("salad", 1), ("cucumber", 1), ("tomato", 1), ("carrot", 1)])
                ]
            },
            {
                "name": "Urban Tiffin",
                "email": "urban@foodguard.local",
                "phone": "+91-9622222222",
                "cuisine": "South Indian & Fast Food",
                "address": "Ground Floor, Galleria Mall, Hiranandani, Powai, Mumbai",
                "rating": Decimal("4.6"),
                "menu": [
                    ("Medu Vada Sambhar Combo", "Golden-fried lentil fritters served with piping hot vegetable sambhar", Decimal("140.00"), "South Indian", "medu_vada1.jpg", [("Medu Vada", 2), ("Sambhar", 1)]),
                    ("Classic Hakka Noodles", "Wok-tossed noodles with shredded cabbage, carrots, and spring onions", Decimal("180.00"), "Chinese", "noodles1.jpg", [("noodles", 1), ("spring onion", 1), ("cabbage", 1)]),
                    ("Veggie Supreme Pizza", "Wood-fired crust loaded with mozzarella, capsicum, sliced tomatoes, and corn", Decimal("320.00"), "Pizza", "pizza1.jpg", [("pizza", 1), ("cheese", 1), ("capsicum", 1), ("tomato", 1)]),
                    ("Creamy Penne Pasta", "Penne tossed in rich cheese sauce with garden herbs and seasonings", Decimal("260.00"), "Pasta", "pasta1.jpg", [("pasta", 1), ("cheese", 1)]),
                    ("Kaju Katli (250g)", "Signature diamond-shaped cashew fudge with silver leaf finish", Decimal("250.00"), "Sweets", "kajukatli.jpg", [("kajukatli", 1), ("cashew", 1)]),
                    ("Double Cheese Burger", "Juicy vegetable patty layered with double cheddar, lettuce, and secret sauce", Decimal("190.00"), "Fast Food", "burger2.jpg", [("bun", 1), ("burger", 1), ("cheese", 1)])
                ]
            },
            {
                "name": "Spice Garden",
                "email": "spice@foodguard.local",
                "phone": "+91-9633333333",
                "cuisine": "Mughlai & Desserts",
                "address": "Floor 2, Phoenix Mills, Lower Parel, Mumbai",
                "rating": Decimal("4.8"),
                "menu": [
                    ("Dum Biryani Pulao", "Layered saffron basmati rice with paneer cubes, cashews, and aromatic herbs", Decimal("290.00"), "Mains", "pulao3.jpg", [("rice", 1), ("pulao", 1), ("paneer", 1)]),
                    ("Farmhouse Pizza", "Signature thin crust with melted cheese, bell peppers, onions, and mushrooms", Decimal("340.00"), "Pizza", "pizza2.jpg", [("pizza", 1), ("cheese", 1), ("onion", 1)]),
                    ("Deluxe Maharani Thali", "Royal spread with paneer gravy, daal makhani, fragrant rice, fresh rotis, and curd", Decimal("380.00"), "Thalis", "thali2.jpg", [("thali", 1), ("roti", 2), ("paneer", 1), ("curd", 1)]),
                    ("Grilled Paneer Tikka", "Charred paneer cubes marinated in yogurt and tandoori spices with onions", Decimal("270.00"), "Starters", "panner_tikka2.jpg", [("paneer tikka", 1), ("onion", 1)]),
                    ("Bengal Special Rasgulla", "Spongy, syrupy cottage cheese balls served chilled", Decimal("110.00"), "Desserts", "rasgulla.jpg", [("rasgulla", 2)]),
                    ("Crispy Hot Jalebi", "Spiral saffron fritters soaked in rose-infused warm sugar syrup", Decimal("100.00"), "Desserts", "jalebi.jpg", [("jalebi", 1)])
                ]
            }
        ]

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

        # Write seed credentials file
        cred_file_path = ROOT_DIR / "seed_credentials.md"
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

        print(f"Credentials written to {cred_file_path}")

    except Exception as e:
        db.rollback()
        print(f"Error during seeding: {e}")
        raise e
    finally:
        db.close()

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
