MENMOZHI RETAIL PLATFORM - CONSOLIDATED SOURCE SNAPSHOT

This package contains the React/Vite frontend and FastAPI backend source,
including the available API modules, SQLAlchemy models, services, Alembic
migrations, Dockerfiles, and the latest Virtual Try-On UI update.

Project layout:
- frontend/: React 19 + Vite application
- backend/: FastAPI application, API routers, models, services and migrations
- backend/.env.example: environment variable template (no real credentials)
- .gitignore: excludes secrets, local databases, uploads, caches and build output

Verification performed on this archive:
- ZIP extraction and file inventory completed.
- Python syntax parsing: 46 Python files checked, zero syntax errors.
- Alembic migration inventory: 14 migration files found; revision chain is
  sequential from 0001 through 0014 in the source metadata.
- Frontend local import-path scan: no missing relative imports detected.
- Frontend production build: NOT VERIFIED. npm dependency installation did not
  finish in the packaging environment, so Vite was unavailable for the build.
- Runtime integration, database migration execution, API tests, browser tests,
  payment/email provider tests, and production VPS parity: NOT VERIFIED.

IMPORTANT SAFETY / DEPLOYMENT NOTES:
- This is the latest source snapshot available in the working files, with the
  Virtual Try-On UI patch overlaid. It is not a fresh export from the live VPS.
- Copy backend/.env.example to backend/.env and replace all placeholders.
  Never commit .env or share production credentials.
- Preserve production database, uploads, tunnel configuration and secrets.
  Do not overwrite these with this source archive.
- Review backend/configure_production.py before use; do not run it blindly.
- Install dependencies and run the frontend build and backend tests before
  deploying. Do not deploy to production solely on the basis of syntax checks.
