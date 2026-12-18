"""Legacy billing router.

Razorpay credentials are configured only through server-side environment variables.
There are intentionally no user-facing gateway credential endpoints.
"""
from fastapi import APIRouter

router = APIRouter(prefix="/billing", tags=["billing"])
