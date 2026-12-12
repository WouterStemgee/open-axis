from flask import Blueprint, Flask

app = Flask(__name__)
items = Blueprint("items", __name__, url_prefix="/items")


@items.route("/<int:item_id>", methods=["GET", "DELETE"])
def item(item_id):
    return str(item_id)


@app.get("/health")
def health():
    return "ok"
