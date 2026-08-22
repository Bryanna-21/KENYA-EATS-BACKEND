"""
Seeds the database with a platform admin account, sample vendor
accounts, and a large, varied catalog of hotels/restaurants spread
across major Kenyan towns -- so the app demos at realistic scale
instead of with two placeholder restaurants.

PRODUCTION GUARD: this script refuses to run when ENV=production
unless ALLOW_SEED_IN_PRODUCTION=true is explicitly set (and even then,
config.py's startup validation already rejects that combination) --
demo accounts with known passwords (admin123, customer123, vendor123)
must never exist in a real deployment.

Run with:  python -m app.seed
"""
import random
import sys

from .config import settings
from .database import Base, SessionLocal, engine
from . import models
from .auth import hash_password

if settings.is_production and not settings.ALLOW_SEED_IN_PRODUCTION:
    print(
        "Refusing to seed: ENV=production. Demo accounts with known passwords "
        "must never be created in a production database.",
        file=sys.stderr,
    )
    sys.exit(1)

Base.metadata.create_all(bind=engine)

TOWNS = ["Nairobi", "Mombasa", "Kisumu", "Nakuru", "Eldoret", "Thika", "Nyeri", "Kakamega", "Malindi", "Kitale"]

CUISINE_TEMPLATES = [
    ("Nyama Choma Spot", "Nyama Choma", [
        ("Grilled Goat Meat (1kg)", 1200, "Main", False, 1),
        ("Grilled Beef Ribs", 900, "Main", False, 1),
        ("Kachumbari", 100, "Side", True, 0),
        ("Ugali", 50, "Side", True, 0),
        ("Sukuma Wiki", 80, "Side", True, 0),
        ("Chapati", 40, "Side", True, 0),
        ("Tusker Lager", 250, "Drinks", True, 0),
    ]),
    ("Swahili Kitchen", "Swahili", [
        ("Biryani (Beef)", 450, "Main", False, 2),
        ("Biryani (Chicken)", 420, "Main", False, 2),
        ("Pilau", 350, "Main", False, 1),
        ("Mahamri", 120, "Breakfast", True, 0),
        ("Viazi Karai", 150, "Snacks", True, 1),
        ("Tamarind Juice", 150, "Drinks", True, 0),
    ]),
    ("Fast Food Corner", "Fast Food", [
        ("Beef Burger", 380, "Main", False, 0),
        ("Chicken Wings (6pc)", 420, "Main", False, 2),
        ("French Fries", 200, "Side", True, 0),
        ("Chicken Sandwich", 350, "Main", False, 0),
        ("Soda 500ml", 100, "Drinks", True, 0),
        ("Milkshake", 250, "Drinks", True, 0),
    ]),
    ("Mama Mboga Cafe", "Local", [
        ("Githeri", 150, "Main", True, 0),
        ("Beef Stew with Ugali", 250, "Main", False, 1),
        ("Fish Stew with Rice", 350, "Main", False, 1),
        ("Chapati Beans", 150, "Main", True, 1),
        ("Mandazi", 20, "Breakfast", True, 0),
        ("Tea", 50, "Drinks", True, 0),
    ]),
    ("Coastal Grill House", "Coastal", [
        ("Coconut Fish Curry", 550, "Main", False, 2),
        ("Grilled Prawns", 800, "Main", False, 1),
        ("Coconut Rice", 200, "Side", True, 0),
        ("Bhajia", 150, "Snacks", True, 1),
        ("Passion Juice", 150, "Drinks", True, 0),
    ]),
    ("Pizza & Pasta House", "Italian", [
        ("Margherita Pizza", 900, "Main", True, 0),
        ("Pepperoni Pizza", 1100, "Main", False, 0),
        ("Chicken Alfredo Pasta", 850, "Main", False, 0),
        ("Garlic Bread", 250, "Side", True, 0),
        ("Iced Tea", 180, "Drinks", True, 0),
    ]),
    ("Healthy Bites", "Salads & Health Food", [
        ("Grilled Chicken Salad", 500, "Main", False, 0),
        ("Quinoa Veggie Bowl", 550, "Main", True, 0),
        ("Avocado Toast", 350, "Breakfast", True, 0),
        ("Fresh Fruit Smoothie", 300, "Drinks", True, 0),
    ]),
    ("Indian Spice House", "Indian", [
        ("Butter Chicken", 650, "Main", False, 1),
        ("Paneer Tikka Masala", 550, "Main", True, 2),
        ("Chicken Tikka Biryani", 600, "Main", False, 2),
        ("Naan Bread", 100, "Side", True, 0),
        ("Mango Lassi", 220, "Drinks", True, 0),
    ]),
    ("Chinese Wok", "Chinese", [
        ("Sweet & Sour Chicken", 550, "Main", False, 1),
        ("Beef Fried Rice", 500, "Main", False, 0),
        ("Vegetable Spring Rolls", 300, "Snacks", True, 0),
        ("Chicken Chow Mein", 500, "Main", False, 1),
    ]),
    ("Breakfast Junction", "Breakfast", [
        ("Full English Breakfast", 550, "Breakfast", False, 0),
        ("Pancakes with Honey", 300, "Breakfast", True, 0),
        ("Omelette & Toast", 280, "Breakfast", True, 0),
        ("Fresh Coffee", 150, "Drinks", True, 0),
    ]),
]

HOTEL_NAME_PREFIXES = [
    "Mama", "Chef's", "Golden", "Savannah", "Royal", "Jambo", "Baraka",
    "Sunrise", "Delight", "Prime", "Cozy", "Uhuru", "Simba", "Zawadi",
    "Karibu", "Fresh", "Taste of", "Original", "Classic", "Urban",
]


def make_hotel_name(template_name: str, index: int) -> str:
    prefix = HOTEL_NAME_PREFIXES[index % len(HOTEL_NAME_PREFIXES)]
    return f"{prefix} {template_name}"


def run():
    db = SessionLocal()
    try:
        if db.query(models.User).filter(models.User.email == "admin@kenyaeats.co.ke").first():
            print("Database already seeded. Skipping.")
            return

        admin = models.User(
            name="Platform Admin",
            email="admin@kenyaeats.co.ke",
            phone="0700000000",
            hashed_password=hash_password("admin123"),
            role=models.UserRole.admin,
        )
        demo_customer = models.User(
            name="Demo Customer",
            email="customer@kenyaeats.co.ke",
            phone="0711111111",
            hashed_password=hash_password("customer123"),
            role=models.UserRole.customer,
            default_address="Kilimani, Nairobi",
        )
        db.add_all([admin, demo_customer])
        db.commit()

        random.seed(42)
        hotel_count = 0

        for town in TOWNS:
            # Each town gets every cuisine template at least once, so
            # the platform reads as genuinely multi-hotel per town —
            # this scales linearly: add a town or a template and the
            # catalog grows automatically.
            for idx, (template_name, cuisine, menu_items) in enumerate(CUISINE_TEMPLATES):
                vendor = models.User(
                    name=f"{town} {template_name} Owner",
                    email=f"vendor{hotel_count}@kenyaeats.co.ke",
                    phone=f"07{random.randint(10000000, 99999999)}",
                    hashed_password=hash_password("vendor123"),
                    role=models.UserRole.vendor,
                )
                db.add(vendor)
                db.flush()

                hotel = models.Hotel(
                    owner_id=vendor.id,
                    name=make_hotel_name(template_name, hotel_count),
                    description=f"Authentic {cuisine} cuisine, delivered hot and fresh in {town}.",
                    cuisine_type=cuisine,
                    town=town,
                    address=f"{town} CBD",
                    phone=vendor.phone,
                    image_url=f"https://picsum.photos/seed/hotel{hotel_count}/400/240",
                    opening_time="07:00",
                    closing_time="22:00",
                    is_open=True,
                    status=models.VendorStatus.approved,
                    delivery_fee=random.choice([80, 100, 120, 150]),
                    min_order_amount=random.choice([0, 200, 300]),
                    rating_avg=round(random.uniform(3.6, 4.9), 1),
                    rating_count=random.randint(5, 500),
                )
                db.add(hotel)
                db.flush()

                for name, price, category, is_veg, spice in menu_items:
                    db.add(models.MenuItem(
                        hotel_id=hotel.id,
                        name=name,
                        description=f"{name} — a {cuisine} favorite.",
                        category=category,
                        price=float(price),
                        image_url=f"https://picsum.photos/seed/item{hotel_count}{name[:3]}/300/200",
                        is_available=True,
                        is_vegetarian=is_veg,
                        spice_level=spice,
                        times_ordered=random.randint(0, 300),
                    ))
                hotel_count += 1

        db.commit()
        print(f"Seeded {hotel_count} hotels across {len(TOWNS)} towns "
              f"({len(CUISINE_TEMPLATES)} cuisines each), plus admin + demo customer accounts.")
        print("Admin login:    admin@kenyaeats.co.ke / admin123")
        print("Customer login: customer@kenyaeats.co.ke / customer123")
        print("Vendor logins:  vendor0@kenyaeats.co.ke ... / vendor123")
    finally:
        db.close()


if __name__ == "__main__":
    run()
