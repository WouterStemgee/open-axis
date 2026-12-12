import requests


def calls():
    requests.get("http://a/items/special")
    requests.get("http://a/items/1")
    requests.get("http://a/other")
    # requests.get("http://b/items/1")
    return requests.get("/")
