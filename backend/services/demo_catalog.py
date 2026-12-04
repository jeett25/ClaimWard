"""The restaurants and dishes the demonstration runs on.

This lived inside scripts/seed_data.py, which was fine while seeding was the
only thing that needed it. The 24-hour refresh needs the same definition to
restore a menu somebody has edited, and two copies of a catalogue would drift
within a week, so it lives here and both import it.

Nothing here touches the database. It is data plus the two rules that turn a
dish's ingredient list into detection mappings.
"""

from decimal import Decimal
from typing import Dict, List, Tuple

# The detector class that stands for the whole dish, as opposed to one of its
# components. "Crispy Veg Burger" is represented by `burger`, not by `bun` or
# `lettuce`.
#
# This drives claim magnitude: a customer claiming the primary class is missing
# is claiming a whole item (MAJOR, refundable), while claiming a component is
# claiming an ingredient (MINOR, goodwill path). See
# docs/COMPLAINT_SYSTEM_DESIGN.md section 6.
PRIMARY_DETECTION_CLASS: Dict[str, str] = {
    "Paneer Tikka Platter": "paneer",
    "Special Veg Pulao": "pulao",
    "Crispy Veg Burger": "burger",
    "Authentic Royal Thali": "thali",
    "Gulab Jamun (2 Pcs)": "gulabjamun",
    "Fresh Garden Salad": "salad",
    "Medu Vada Sambhar Combo": "Medu Vada",
    "Classic Hakka Noodles": "noodles",
    "Veggie Supreme Pizza": "pizza",
    "Creamy Penne Pasta": "pasta",
    "Kaju Katli (250g)": "kajukatli",
    "Double Cheese Burger": "burger",
    "Dum Biryani Pulao": "pulao",
    "Farmhouse Pizza": "pizza",
    "Deluxe Maharani Thali": "thali",
    "Grilled Paneer Tikka": "paneer tikka",
    "Bengal Special Rasgulla": "rasgulla",
    "Crispy Hot Jalebi": "jalebi",
}

# Ingredients with no sensible count. The detector emits an arbitrary number of
# boxes for scattered, grated or poured things, so counting them is noise:
# these are checked for presence only. A dish's primary ingredient is always
# counted whatever this set says, because a shortfall on it drives the refund.
#
# Matched case-insensitively. The detector's own class list is inconsistent
# about capitals ("Sambhar", "Medu Vada", "noodles"), and an earlier version
# compared raw strings, so `Sambhar` missed this set and was counted. Counting
# a bowl of sambhar is exactly the noise the set exists to avoid.
UNCOUNTABLE_CLASSES = {
    "rice", "daal", "sambhar", "salad", "cheese", "curd",
    "spring onion", "cabbage", "lettuce", "cucumber", "carrot",
    "green peas", "capsicum", "onion", "tomato",
}

# Ingredients a customer may ask to leave out at checkout. The primary
# ingredient is never removable: a burger without its burger is not an order.
#
# These matter more than they look. An excluded ingredient that the detector
# then FINDS is positive evidence, which makes it the most reliable verdict the
# system can produce and the only one that does not lean on the absence rule.
REMOVABLE_CLASSES = {
    "onion", "capsicum", "tomato", "cheese", "spring onion", "cabbage",
    "lettuce", "cucumber", "carrot", "green peas", "curd", "salad", "paneer",
}


def mapping_rules(ing_class: str, is_primary: bool) -> Tuple[str, bool]:
    """(measurement, is_removable) for one seeded ingredient."""
    key = ing_class.strip().lower()
    measurement = "COUNTED" if is_primary or key not in UNCOUNTABLE_CLASSES else "PRESENCE"
    return measurement, (key in REMOVABLE_CLASSES and not is_primary)


# Olive Kitchen is the one a visitor is steered to, so its menu is chosen for
# what can actually be demonstrated rather than for realism:
#
#   noodles and Medu Vada are the two strongest classes in the training
#   results, so a detection there is likely to land;
#   Medu Vada counts to two, which shows the short-count path;
#   pizza, burger, pasta and salad carry removable toppings, which is how the
#   exclusion case gets demonstrated;
#   Gulab Jamun has exactly one ingredient, which is the edge case the absence
#   rule had to be rewritten for.
#
# The dishes Olive Kitchen used to carry moved to Urban Tiffin rather than
# being duplicated, so no two restaurants serve the same thing.
RESTAURANT_CONFIGS: List[dict] = [
    {
        "name": "Olive Kitchen",
        "email": "olive@foodguard.local",
        "phone": "+91-9611111111",
        "cuisine": "All Day Kitchen",
        "address": "Shop 14, Linking Road, Bandra West, Mumbai",
        "rating": Decimal("4.7"),
        "menu": [
            ("Veggie Supreme Pizza", "Wood-fired crust loaded with mozzarella, capsicum and sliced onions", Decimal("320.00"), "Pizza", "pizza1.jpg",
             [("pizza", 1), ("cheese", 1), ("capsicum", 1), ("onion", 1)]),
            ("Double Cheese Burger", "Vegetable patty layered with double cheddar, crisp lettuce and ripe tomato", Decimal("190.00"), "Fast Food", "burger1.jpg",
             [("bun", 1), ("burger", 1), ("cheese", 1), ("lettuce", 1), ("tomato", 1)]),
            ("Classic Hakka Noodles", "Wok-tossed noodles with shredded cabbage, capsicum and spring onions", Decimal("180.00"), "Chinese", "noodles1.jpg",
             [("noodles", 1), ("cabbage", 1), ("capsicum", 1), ("spring onion", 1)]),
            ("Medu Vada Sambhar Combo", "Two golden-fried lentil fritters with piping hot vegetable sambhar", Decimal("140.00"), "South Indian", "medu_vada1.jpg",
             [("Medu Vada", 2), ("Sambhar", 1)]),
            ("Creamy Penne Pasta", "Penne tossed in a rich cheese sauce with garden herbs", Decimal("260.00"), "Pasta", "pasta1.jpg",
             [("pasta", 1), ("cheese", 1)]),
            ("Fresh Garden Salad", "Crisp lettuce, cucumber, tomato and carrot seasoned with herbs", Decimal("120.00"), "Sides", "salad1.jpg",
             [("salad", 1), ("lettuce", 1), ("cucumber", 1), ("tomato", 1), ("carrot", 1)]),
            ("Gulab Jamun (2 Pcs)", "Soft milk dumplings soaked in fragrant cardamom sugar syrup", Decimal("90.00"), "Desserts", "gulab_jamun.jpg",
             [("gulabjamun", 2)]),
        ],
    },
    {
        "name": "Urban Tiffin",
        "email": "urban@foodguard.local",
        "phone": "+91-9622222222",
        "cuisine": "North Indian & Sweets",
        "address": "Ground Floor, Galleria Mall, Hiranandani, Powai, Mumbai",
        "rating": Decimal("4.6"),
        "menu": [
            ("Paneer Tikka Platter", "Marinated cottage cheese char-grilled with bell peppers and onions", Decimal("280.00"), "Starters", "paneer_tikka3.jpg",
             [("paneer", 2), ("capsicum", 2), ("onion", 2)]),
            ("Special Veg Pulao", "Fragrant basmati rice cooked with seasonal vegetables and garden peas", Decimal("220.00"), "Mains", "pulao2.jpg",
             [("rice", 1), ("pulao", 1), ("green peas", 1)]),
            ("Crispy Veg Burger", "Potato and vegetable patty with crisp lettuce and ripe tomatoes", Decimal("160.00"), "Fast Food", "burger2.jpg",
             [("bun", 1), ("burger", 1), ("lettuce", 1), ("tomato", 1)]),
            ("Authentic Royal Thali", "Soft rotis, aromatic daal, spiced sabji, rice and fresh salad", Decimal("350.00"), "Thalis", "thali1.jpg",
             [("thali", 1), ("roti", 2), ("daal", 1), ("rice", 1), ("salad", 1)]),
            ("Kaju Katli (250g)", "Diamond-shaped cashew fudge with a silver leaf finish", Decimal("250.00"), "Sweets", "kajukatli.jpg",
             [("kajukatli", 1), ("cashew", 1)]),
        ],
    },
    {
        "name": "Spice Garden",
        "email": "spice@foodguard.local",
        "phone": "+91-9633333333",
        "cuisine": "Mughlai & Desserts",
        "address": "Floor 2, Phoenix Mills, Lower Parel, Mumbai",
        "rating": Decimal("4.8"),
        "menu": [
            ("Dum Biryani Pulao", "Layered saffron basmati rice with paneer cubes, cashews and aromatic herbs", Decimal("290.00"), "Mains", "pulao3.jpg",
             [("rice", 1), ("pulao", 1), ("paneer", 1)]),
            ("Farmhouse Pizza", "Signature thin crust with melted cheese, bell peppers, onions and mushrooms", Decimal("340.00"), "Pizza", "pizza2.jpg",
             [("pizza", 1), ("cheese", 1), ("onion", 1)]),
            ("Deluxe Maharani Thali", "Royal spread with paneer gravy, daal makhani, rice, rotis and curd", Decimal("380.00"), "Thalis", "thali2.jpg",
             [("thali", 1), ("roti", 2), ("paneer", 1), ("curd", 1)]),
            ("Grilled Paneer Tikka", "Charred paneer cubes marinated in yogurt and tandoori spices with onions", Decimal("270.00"), "Starters", "panner_tikka2.jpg",
             [("paneer tikka", 1), ("onion", 1)]),
            ("Bengal Special Rasgulla", "Spongy, syrupy cottage cheese balls served chilled", Decimal("110.00"), "Desserts", "rasgulla.jpg",
             [("rasgulla", 2)]),
            ("Crispy Hot Jalebi", "Spiral saffron fritters soaked in rose-infused warm sugar syrup", Decimal("100.00"), "Desserts", "jalebi.jpg",
             [("jalebi", 1)]),
        ],
    },
]
