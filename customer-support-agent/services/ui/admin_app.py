"""Admin UI for support staff: list tickets and update their status (FR-08).

Run: streamlit run services/ui/admin_app.py
"""

from __future__ import annotations

try:
    from services.ui.app import run_app
except ModuleNotFoundError:  # pragma: no cover
    from app import run_app

if __name__ == "__main__":
    run_app(default_page="admin")
