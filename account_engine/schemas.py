"""Request and response bodies for the account routes."""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from . import passwords

MAX_USERNAME_LENGTH = 20

# Lowercase so the database's plain unique constraint is case insensitive, and
# no punctuation besides "_" so a handle reads the same typed or spoken.
HANDLE_PATTERN = r"^[a-z][a-z0-9_]{2,19}$"


# --- mnemonic sign-in -------------------------------------------------------
class ChallengeRequest(BaseModel):
    public_key: str


class ChallengeResponse(BaseModel):
    public_key: str
    challenge: str
    expires_at: str


class RegisterRequest(BaseModel):
    public_key: str
    challenge: str
    signature: str
    # Required, so a freshly minted keypair cannot bypass the invite gate.
    invite_code: str
    label: Optional[str] = Field(default=None, max_length=100)


class LoginRequest(BaseModel):
    public_key: str
    challenge: str
    signature: str


class AuthResponse(BaseModel):
    public_key: str
    label: Optional[str]
    session_token: str
    expires_at: str
    created: bool


# --- email sign-in ----------------------------------------------------------
class EmailRegisterRequest(BaseModel):
    email: str
    password: str
    invite_code: str
    label: Optional[str] = Field(default=None, max_length=100)


class EmailLoginRequest(BaseModel):
    email: str
    password: str


class EmailTokenRequest(BaseModel):
    token: str


class EmailOnlyRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    password: str


# --- device-code pairing (Android TV) ---------------------------------------
class DeviceStartRequest(BaseModel):
    device_name: Optional[str] = Field(default=None, max_length=100)


class DeviceStartResponse(BaseModel):
    device_code: str
    user_code: str
    expires_in: int
    interval: int
    verification_uri: str
    verification_uri_complete: str


class DeviceTokenRequest(BaseModel):
    device_code: str


class DevicePairedUser(BaseModel):
    user_id: int
    label: Optional[str] = None
    email: Optional[str] = None
    public_key: Optional[str] = None
    username: Optional[str] = None


class DeviceTokenPendingResponse(BaseModel):
    status: Literal["pending"] = "pending"


class DeviceTokenApprovedResponse(BaseModel):
    status: Literal["approved"] = "approved"
    session_token: str
    expires_at: str
    user: DevicePairedUser


class DeviceApproveRequest(BaseModel):
    user_code: str


class DeviceApproveResponse(BaseModel):
    status: Literal["approved"] = "approved"


# --- profile ------------------------------------------------------------------
class UsernameIn(BaseModel):
    # Empty or null clears it, falling back to a generic greeting.
    username: Optional[str] = Field(default=None, max_length=MAX_USERNAME_LENGTH)


class HandleIn(BaseModel):
    handle: str = Field(..., max_length=40)


class OwnerProof(BaseModel):
    """Proof that the caller is the account holder and not a stolen token: the
    password, or a challenge signed with the mnemonic. Either one the account
    has will do."""

    password: Optional[str] = Field(None, max_length=passwords.MAX_PASSWORD_LENGTH)
    challenge: Optional[str] = None
    signature: Optional[str] = None


class LinkEmailRequest(BaseModel):
    """A mnemonic account adding an email and password as a second way in. The
    signed challenge proves the mnemonic, since the session alone must never be
    enough to add a login."""

    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=passwords.MAX_PASSWORD_LENGTH)
    challenge: str
    signature: str


# --- message encryption keys ----------------------------------------------------
# Sizes are exact, so a malformed key or wrap is refused here rather than found
# by a member's browser later. docs/e2ee.md has the scheme.
B64URL = r"^[A-Za-z0-9_-]+$"
WrapMethod = Literal["mnemonic", "password", "recovery"]


class KeyWrap(BaseModel):
    method: WrapMethod
    salt: str = Field(..., pattern=B64URL, min_length=22, max_length=22)
    nonce: str = Field(..., pattern=B64URL, min_length=16, max_length=16)
    # A 48-byte PKCS#8 X25519 private key plus the 16-byte GCM tag.
    ciphertext: str = Field(..., pattern=B64URL, min_length=86, max_length=86)


class KeySetup(BaseModel):
    public_key: str = Field(..., pattern=B64URL, min_length=43, max_length=43)
    wraps: List[KeyWrap] = Field(..., min_length=1, max_length=3)
    proof: OwnerProof


class WrapsUpdate(BaseModel):
    key_id: str = Field(..., max_length=64)
    wraps: List[KeyWrap] = Field(..., min_length=1, max_length=3)
    proof: OwnerProof


# --- library ------------------------------------------------------------------
class FavoriteIn(BaseModel):
    tmdb_id: Optional[int] = None
    anilist_id: Optional[int] = None
    season_number: Optional[int] = None
    media_type: Optional[str] = None
    title: Optional[str] = None
    poster: Optional[str] = None
    list_name: str = Field(default="favorites", min_length=1, max_length=100)

    @model_validator(mode="after")
    def _need_an_id(self):
        if self.tmdb_id is None and self.anilist_id is None:
            raise ValueError("Provide at least one of tmdb_id or anilist_id")
        return self


class ProgressIn(BaseModel):
    tmdb_id: Optional[int] = None
    anilist_id: Optional[int] = None
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    position_seconds: Optional[float] = None
    duration_seconds: Optional[float] = None
    # 'in_progress' or 'completed'; inferred from the position when omitted.
    status: Optional[str] = None
    title: Optional[str] = None
    poster: Optional[str] = None
    # 'movie' and 'manga' get their own key namespaces; 'local' is on-disk media
    # identified by local_id, its path token.
    media_type: Optional[str] = None
    local_id: Optional[str] = None

    @model_validator(mode="after")
    def _need_an_id(self):
        if self.tmdb_id is None and self.anilist_id is None and self.local_id is None:
            raise ValueError("Provide at least one of tmdb_id, anilist_id or local_id")
        return self


# --- admin --------------------------------------------------------------------
class UserUpdate(BaseModel):
    is_admin: Optional[bool] = None
    email_verified: Optional[bool] = None
    chat_enabled: Optional[bool] = None
    music_enabled: Optional[bool] = None
    # Absent leaves the budget alone, a number sets it, and 0 freezes the user
    # without revoking access. Clearing it back to the global default needs its
    # own flag, because JSON null and an omitted field look the same here.
    chat_monthly_token_budget: Optional[int] = Field(None, ge=0)
    chat_budget_reset: Optional[bool] = None


class BroadcastEmail(BaseModel):
    subject: str = Field(..., min_length=1, max_length=200)
    message: str = Field(..., min_length=1, max_length=20000)
    # Unverified addresses may not belong to the account holder.
    verified_only: bool = True


class InviteCreate(BaseModel):
    count: int = Field(1, ge=1, le=50)
    ttl_hours: Optional[int] = Field(None, ge=1, le=8760)
