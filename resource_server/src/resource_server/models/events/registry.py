from types import MappingProxyType
from typing import Final

from resource_auxillary.strings import EventName

from resource_server.models.database import Anime, Comment, Forum, Post, User
from resource_server.models.events._constants import NULL_COUNTER_INTEGER_DATA_SENTINEL
from resource_server.models.events.typing import (
    t_event_counter_update_data_mapping_type,
)

EVENT_COUNTER_UPDATE_DATA_MAPPING: Final[t_event_counter_update_data_mapping_type] = (
    MappingProxyType(
        {
            EventName.ANIME_SUB: ((Anime.members, 1),),
            EventName.ANIME_UNSUB: ((Anime.members, -1),),
            EventName.FORUM_SUB: ((Forum.subscribers, 1), (User.aura, 1)),
            EventName.FORUM_UNSUB: ((Forum.subscribers, -1), (User.aura, -1)),
            EventName.POST_CREATE: ((Forum.posts, 1), (User.total_posts, 1)),
            EventName.POST_DELETE: ((Forum.posts, -1), (User.total_posts, -1)),
            EventName.POST_SAVE: ((Post.saves, 1), (User.aura, 1)),
            EventName.POST_UNSAVE: ((Post.saves, -1), (User.aura, -1)),
            EventName.POST_VOTE: (
                (Post.score, NULL_COUNTER_INTEGER_DATA_SENTINEL),
                (User.aura, NULL_COUNTER_INTEGER_DATA_SENTINEL),
            ),
            EventName.POST_UNVOTE: (
                (Post.score, NULL_COUNTER_INTEGER_DATA_SENTINEL),
                (User.aura, NULL_COUNTER_INTEGER_DATA_SENTINEL),
            ),
            EventName.COMMENT_CREATE: (
                (Post.total_comments, 1),
                (User.total_comments, 1),
            ),
            EventName.COMMENT_DELETE: (
                (Post.total_comments, -1),
                (User.total_comments, -1),
            ),
            EventName.COMMENT_REPORT: ((Comment.reports, 1),),
            EventName.COMMENT_VOTE: (
                (Comment.score, NULL_COUNTER_INTEGER_DATA_SENTINEL),
                (User.aura, NULL_COUNTER_INTEGER_DATA_SENTINEL),
            ),
            EventName.COMMENT_UNVOTE: (
                (Comment.score, NULL_COUNTER_INTEGER_DATA_SENTINEL),
                (User.aura, NULL_COUNTER_INTEGER_DATA_SENTINEL),
            ),
        }
    )
)
