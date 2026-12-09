from pydantic import BaseModel, EmailStr, Field
class LoginIn(BaseModel): email: EmailStr; password: str = Field(min_length=8); captcha_id: str | None = None; captcha_answer: str | None = None
class UserOut(BaseModel): id: str; email: EmailStr; full_name: str; role: str; is_active: bool
class TokenOut(BaseModel): access_token: str; refresh_token: str; token_type: str = "bearer"; user: UserOut; session_id: str | None = None
class RefreshIn(BaseModel): refresh_token: str
class BranchIn(BaseModel): code: str = Field(min_length=2,max_length=30); name: str; phone: str|None=None; email: EmailStr|None=None; address: str|None=None; city: str|None=None; state: str|None=None; pincode: str|None=None
class BusinessIn(BaseModel): display_name: str; legal_name: str|None=None; tagline: str|None=None; email: str|None=None; phone: str|None=None; website: str|None=None; gstin: str|None=None; currency: str="INR"; timezone: str="Asia/Kolkata"; logo_url: str|None=None


class StaffCreateIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10)
    phone: str | None = None
    role_code: str = "end_user"
    branch_ids: list[str] = Field(default_factory=list)
    permission_codes: list[str] = Field(default_factory=list)

class StaffUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=3, max_length=160)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=30)
    role_code: str | None = Field(default=None, pattern="^(admin|end_user|customer)$")
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = Field(default=None, max_length=12)
    country: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None
    branch_ids: list[str] | None = None
    permission_codes: list[str] | None = None

class OtpRequestIn(BaseModel):
    email: EmailStr
    purpose: str = Field(pattern="^(verify_email|password_reset)$")

class OtpVerifyIn(BaseModel):
    email: EmailStr
    purpose: str = Field(pattern="^(verify_email|password_reset)$")
    code: str = Field(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")


class PasswordResetIn(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")
    new_password: str = Field(min_length=10)

class CaptchaVerifyIn(BaseModel):
    challenge_id: str
    answer: str = Field(min_length=1, max_length=8)
