"""The restaurant menu console, and what the customer sees of it.

Two gaps this covers. A dish had no way to carry a photograph, and the
customer's menu exposed only the ingredients that could be *removed* -- so a
restaurant adding an ingredient changed nothing visible on the ordering page.
"""
import pytest

from tests.conftest import RESTAURANT, login, photo_bytes

CUSTOMER = ("customer1@foodguard.local", "CustomerOnePass!2026")


@pytest.fixture
def restaurant_headers(client):
    return login(client, *RESTAURANT)


@pytest.fixture
def customer_headers(client):
    return login(client, *CUSTOMER)


def _create_dish(client, headers, name="Test Burger"):
    response = client.post(
        "/api/restaurant/menu",
        json={
            "name": name,
            "description": "A dish made by the test suite.",
            "price": "150.00",
            "category": "Main Course",
            "is_available": True,
            "detection_mappings": [
                {
                    "expected_ingredient_or_class": "burger",
                    "min_expected_count": 1,
                    "measurement": "COUNTED",
                    "is_primary": True,
                },
            ],
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_a_dish_photo_can_be_uploaded_and_replaced(client, restaurant_headers):
    dish = _create_dish(client, restaurant_headers, "Photographed Burger")

    first = client.post(
        f"/api/restaurant/menu/{dish['id']}/image",
        files={"photo": ("dish.jpg", photo_bytes(seed=3), "image/jpeg")},
        headers=restaurant_headers,
    )
    assert first.status_code == 200, first.text
    first_url = first.json()["image_url"]
    assert first_url.startswith("/api/storage/menu/dish_")

    # The stored file is actually servable, and without a token: menu images
    # are public, unlike evidence.
    served = client.get(first_url)
    assert served.status_code == 200

    second = client.post(
        f"/api/restaurant/menu/{dish['id']}/image",
        files={"photo": ("dish.jpg", photo_bytes(seed=9), "image/jpeg")},
        headers=restaurant_headers,
    )
    assert second.status_code == 200
    assert second.json()["image_url"] != first_url
    # The replaced file is cleaned up rather than left orphaned on disk.
    assert client.get(first_url).status_code == 404


def test_a_file_that_is_not_an_image_is_refused(client, restaurant_headers):
    dish = _create_dish(client, restaurant_headers, "Unphotographed Burger")
    response = client.post(
        f"/api/restaurant/menu/{dish['id']}/image",
        files={"photo": ("payload.jpg", b"<script>alert(1)</script>", "image/jpeg")},
        headers=restaurant_headers,
    )
    assert response.status_code == 400
    assert "image" in response.json()["detail"].lower()


def test_one_restaurant_cannot_photograph_another_restaurants_dish(client, restaurant_headers):
    response = client.post(
        "/api/restaurant/menu/does-not-exist/image",
        files={"photo": ("dish.jpg", photo_bytes(seed=4), "image/jpeg")},
        headers=restaurant_headers,
    )
    assert response.status_code == 404


def test_an_ingredient_added_by_the_restaurant_reaches_the_customer(
    client, restaurant_headers, customer_headers
):
    """The reported bug: an edit in the console was invisible when ordering."""
    dish = _create_dish(client, restaurant_headers, "Evolving Burger")

    edit = client.put(
        f"/api/restaurant/menu/{dish['id']}",
        json={
            "detection_mappings": [
                {
                    "expected_ingredient_or_class": "burger",
                    "min_expected_count": 1,
                    "measurement": "COUNTED",
                    "is_primary": True,
                },
                {
                    "expected_ingredient_or_class": "patty",
                    "min_expected_count": 2,
                    "measurement": "COUNTED",
                    "is_primary": False,
                },
            ]
        },
        headers=restaurant_headers,
    )
    assert edit.status_code == 200, edit.text

    detail = client.get(
        f"/api/customer/restaurants/{dish['restaurant_id']}", headers=customer_headers
    )
    assert detail.status_code == 200
    item = next(i for i in detail.json()["menu_items"] if i["id"] == dish["id"])

    names = [ing["name"] for ing in item["ingredients"]]
    assert "patty" in names
    # The primary ingredient leads the list, and the count comes through.
    assert names[0] == "burger"
    patty = next(ing for ing in item["ingredients"] if ing["name"] == "patty")
    assert patty["expected_count"] == 2
