from fastapi import APIRouter, FastAPI

app = FastAPI()
router = APIRouter(prefix="/users")


@router.get("/{user_id}")
def read_user(user_id: int):
    return {}


@router.post("/")
def create_user():
    return {}


@router.put("")
def replace_users():
    return {}
