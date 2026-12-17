from datetime import UTC, datetime
from functools import partial
from typing import Annotated

from auxillary.data_structures.enriched.link_builder import HypermediaLinkBuilder
from auxillary.data_structures.uow import MultiRepositoryWorkCoordinator
from fastapi import Depends

from resource_server.config.app_config import AppConfig
from resource_server.depedencies.local import (
    get_anime_repository,
    get_app_config,
    get_cache_manager,
    get_comment_repository,
    get_forum_repository,
    get_hypermedia_link_builder,
    get_inbox_repository,
    get_key_manager,
    get_multirepository_work_coordinator,
    get_post_repository,
    get_user_repository,
)
from resource_server.depedencies.request import validate_access_token
from resource_server.repositories.anime import AnimeRepository
from resource_server.repositories.comment import CommentRepository
from resource_server.repositories.forum import ForumRepository
from resource_server.repositories.inbox import InboxRepository
from resource_server.repositories.posts import PostRepository
from resource_server.repositories.user import UserRepository
from resource_server.subsystems.cache_manager import CacheManager
from resource_server.subsystems.key_manager import KeyManager
from resource_server.utils.typing import StandardAccessTokenClaims

# repositories
type inbox_repository_dependency_injection = Annotated[
    InboxRepository, Depends(get_inbox_repository)
]
type user_repository_dependency_injection = Annotated[
    UserRepository, Depends(get_user_repository)
]
type anime_repository_dependency_injection = Annotated[
    AnimeRepository, Depends(get_anime_repository)
]
type forum_repository_dependency_injection = Annotated[
    ForumRepository, Depends(get_forum_repository)
]
type post_repository_dependency_injection = Annotated[
    PostRepository, Depends(get_post_repository)
]
type comment_repository_dependency_injection = Annotated[
    CommentRepository, Depends(get_comment_repository)
]

type work_coordinator_dependency_injection = Annotated[
    MultiRepositoryWorkCoordinator, Depends(get_multirepository_work_coordinator)
]

# Subsystems
type cache_manager_dependency_injection = Annotated[
    CacheManager, Depends(get_cache_manager)
]
type key_manager_dependency_injection = Annotated[KeyManager, Depends(get_key_manager)]

# JWTs
type access_token_dependency_injection = Annotated[
    StandardAccessTokenClaims, Depends(validate_access_token)
]

# Request-lifecycle-scoped dependencies
type receipt_time_dependency_injection = Annotated[
    datetime, Depends(partial(datetime.now, tz=UTC))
]

# Configurations
type app_config_dependency_injection = Annotated[AppConfig, Depends(get_app_config)]

# Others
type hypermedia_link_builder_dependency_injection = Annotated[
    HypermediaLinkBuilder, Depends(get_hypermedia_link_builder)
]
