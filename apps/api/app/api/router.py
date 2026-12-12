"""Root API router. Feature routers are mounted here as they are implemented."""

from fastapi import APIRouter

from app.api.routes import assets, categories, folders, health, items, me, nango_connections, notion, spaces, uploads

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(categories.router)
api_router.include_router(assets.router)
api_router.include_router(items.router)
api_router.include_router(folders.router)
api_router.include_router(spaces.router)
api_router.include_router(uploads.router)
api_router.include_router(nango_connections.router)
api_router.include_router(notion.router)
