"""The services the composition root built at startup, as FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Request

from ai_tutor.composition import Services
from ai_tutor.tutor import ProfileService, SessionService, TurnService
from ai_tutor.tutor.learning import ProfileLearner
from ai_tutor.tutor.practice import PracticeService
from ai_tutor.tutor.suggestions import SuggestionService


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def get_profiles(services: Annotated[Services, Depends(get_services)]) -> ProfileService:
    return services.profiles


def get_sessions(services: Annotated[Services, Depends(get_services)]) -> SessionService:
    return services.sessions


def get_turns(services: Annotated[Services, Depends(get_services)]) -> TurnService:
    return services.turns


def get_practice(services: Annotated[Services, Depends(get_services)]) -> PracticeService:
    if services.practice is None:  # Services built by hand, as some tests do
        object.__setattr__(services, "practice", PracticeService(services.chat_model))
    assert services.practice is not None
    return services.practice


def get_learner(services: Annotated[Services, Depends(get_services)]) -> ProfileLearner:
    if services.learner is None:  # Services built by hand, as some tests do
        object.__setattr__(
            services, "learner", ProfileLearner(services.chat_model, services.profiles)
        )
    assert services.learner is not None
    return services.learner


def get_suggestions(services: Annotated[Services, Depends(get_services)]) -> SuggestionService:
    if services.suggestions is None:  # Services built by hand, as some tests do
        object.__setattr__(
            services, "suggestions",
            SuggestionService(services.chat_model, services.turns.knowledge),
        )
    assert services.suggestions is not None
    return services.suggestions


AllServices = Annotated[Services, Depends(get_services)]
Profiles = Annotated[ProfileService, Depends(get_profiles)]
Sessions = Annotated[SessionService, Depends(get_sessions)]
Turns = Annotated[TurnService, Depends(get_turns)]
Practice = Annotated[PracticeService, Depends(get_practice)]
Learner = Annotated[ProfileLearner, Depends(get_learner)]
Suggestions = Annotated[SuggestionService, Depends(get_suggestions)]
