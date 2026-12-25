from fastapi import APIRouter

from app.api.v1 import (
    bindings,
    cameras,
    care_orders,
    detector,
    interactions,
    persons,
    pose,
    system,
    tasks,
    videos,
)

api_router = APIRouter()
api_router.include_router(system.router)
api_router.include_router(detector.router)
api_router.include_router(videos.router)
api_router.include_router(tasks.router)
api_router.include_router(cameras.router)
api_router.include_router(persons.router)
api_router.include_router(care_orders.router)
api_router.include_router(bindings.router)
api_router.include_router(interactions.router)
api_router.include_router(pose.router)
