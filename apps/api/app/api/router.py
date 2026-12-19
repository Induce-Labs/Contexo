"""Root API router. Feature routers are mounted here as they are implemented."""

from fastapi import APIRouter
from app.api.routes import import_jobs, mcp_tokens, retrieval, sync

from app.api.routes import assets, categories, cloud_imports, connections, folders, health, imported_folders, items, me, notion, notion_direct, provider_webhooks, spaces, uploads

api_router = APIRouter()
api_router.include_router(import_jobs.router)
api_router.include_router(sync.router)
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(categories.router)
api_router.include_router(assets.router)
api_router.include_router(items.router)
api_router.include_router(folders.router)
api_router.include_router(spaces.router)
api_router.include_router(retrieval.router)
api_router.include_router(mcp_tokens.router)
api_router.include_router(uploads.router)
api_router.include_router(imported_folders.router)
api_router.include_router(cloud_imports.router)
api_router.include_router(notion.router)
api_router.include_router(notion_direct.router)
api_router.include_router(connections.router)
api_router.include_router(provider_webhooks.router)
