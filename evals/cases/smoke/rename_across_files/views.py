from users import get_user


def show(uid: int) -> dict:
    return get_user(uid)
