import httpx
import requests

BASE = "http://catalog:5000"


def item(item_id):
    return requests.get(f"{BASE}/items/{item_id}")


def remove(item_id):
    return requests.delete(f"http://catalog:5000/items/{item_id}")


def user(user_id):
    with httpx.Client() as client:
        return client.get(f"/users/{user_id}")


def new_user():
    session = requests.Session()
    return session.post("http://users/users")


def unknown():
    return requests.get("https://example.com/items/1")


def health():
    return requests.get(BASE + "/health")


def replace_users():
    return requests.put("http://users/users")
