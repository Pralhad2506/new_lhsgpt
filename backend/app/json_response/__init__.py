"""
LHSGPT - JSON Response Module
Exposes the FastAPI router for registration in main.py.
"""

from app.json_response.json_routes import router

__all__ = ["router"]