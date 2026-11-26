"""The services the composition root built at startup, as FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Request

from ai_tutor.composition import Services
from ai_tutor.tutor import ProfileService, SessionService, TurnService


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def get_profiles(services: Annotated[Services, Depends(get_services)]) -> ProfileService:
    return services.profiles


def get_sessions(services: Annotated[Services, Depends(get_services)]) -> SessionService:
    return services.sessions


def get_turns(services: Annotated[Services, Depends(get_services)]) -> TurnService:
    return services.turns


AllServices = Annotated[Services, Depends(get_services)]
Profiles = Annotated[ProfileService, Depends(get_profiles)]
Sessions = Annotated[SessionService, Depends(get_sessions)]
Turns = Annotated[TurnService, Depends(get_turns)]