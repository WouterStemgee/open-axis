from fastapi import FastAPI

app = FastAPI()


@app.get("/items/{key}")
def item(key: str):
    return {}
