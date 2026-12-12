from fastapi import FastAPI

app = FastAPI()


@app.get("/items/{item_id}")
def item(item_id: int):
    return {}


@app.get("/items/special")
def special():
    return {}


@app.get("/{anything}")
def anything(anything: str):
    return {}
