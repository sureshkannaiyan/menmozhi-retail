# OTP terminal logging

OTP terminal logging is disabled by default because an OTP is an authentication credential.

To enable it temporarily for troubleshooting, set this in the backend environment file:

```dotenv
OTP_TERMINAL_LOG_ENABLED=true
```

Restart the API service and follow its journal:

```bash
sudo systemctl restart menmozhi-retail
sudo journalctl -u menmozhi-retail -f
```

Each issued OTP is written with its purpose, email address, generated time, and expiry time. Current purpose labels include account creation/email verification, password reset, and account password modification.

**Security:** anyone who can read the service logs can use an unexpired OTP. Restrict journal access and retention, and set `OTP_TERMINAL_LOG_ENABLED=false` again when troubleshooting is complete, then restart the service. The OTP is not added to production API responses by this change.
