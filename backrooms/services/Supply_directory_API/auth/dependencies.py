from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from services.Supply_directory_API.auth.security import decode_access_token
from services.Supply_directory_API.auth.services import get_user_by_id
from services.Supply_directory_API.database import get_db
from services.Supply_directory_API.models import AuthenticatedUser


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def resolve_user_from_token(token: str) -> AuthenticatedUser | None:
	"""Resolve a bearer token to an active user, or ``None``.

	Shared by the HTTP dependency and the WebSocket handshake (browsers cannot
	set an ``Authorization`` header on a WebSocket). Any validation or storage
	failure is a rejection, never an exception leaking to the caller.
	"""

	try:
		user_id = decode_access_token(token)
	except (RuntimeError, ValueError):
		return None

	try:
		with get_db() as db:
			user = get_user_by_id(db, user_id)
	except Exception:  # noqa: BLE001 - authentication must fail closed
		return None

	if user is None or not user.is_active:
		return None
	return AuthenticatedUser(id=user_id, **user.model_dump())


def get_current_user(token: str = Depends(oauth2_scheme)) -> AuthenticatedUser:
	user = resolve_user_from_token(token)
	if user is None:
		raise HTTPException(
			status_code=status.HTTP_401_UNAUTHORIZED,
			detail="Invalid authentication credentials",
			headers={"WWW-Authenticate": "Bearer"},
		)
	return user
