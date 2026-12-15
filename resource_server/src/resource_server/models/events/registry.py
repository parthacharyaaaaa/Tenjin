from types import MappingProxyType
from typing import Final

from resource_auxillary.strings import EventName

from resource_server.models.database import Anime, Comment, Forum, Post, User
from resource_server.models.events._constants import NULL_COUNTER_INTEGER_DATA_SENTINEL
from resource_server.models.events.data_classes import (
    CounterUpdateData,
    ForumDownstreamCommentDeletionData,
    ForumDownstreamPostDeletionData,
    PostDownstreamCommentDeletionData,
    UserDownstreamCommentDeletionData,
    UserDownstreamPostDeletionData,
)
from resource_server.models.events.typing import (
    t_downstream_deletion_data_mapping_type,
    t_event_counter_update_data_mapping_type,
)

EVENT_COUNTER_UPDATE_DATA_MAPPING: Final[t_event_counter_update_data_mapping_type] = (
    MappingProxyType(
        {
            EventName.ANIME_SUB: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Anime,
                    counter_column=Anime.members,
                    delta=1,
                ),
            ),
            EventName.ANIME_UNSUB: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Anime,
                    counter_column=Anime.members,
                    delta=-1,
                ),
            ),
            EventName.FORUM_SUB: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Forum,
                    counter_column=Forum.subscribers,
                    delta=1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=1,
                ),
            ),
            EventName.FORUM_UNSUB: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Forum,
                    counter_column=Forum.subscribers,
                    delta=-1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=-1,
                ),
            ),
            EventName.POST_CREATE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Forum,
                    counter_column=Forum.posts,
                    delta=1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.total_posts,
                    delta=1,
                ),
            ),
            EventName.POST_DELETE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Forum,
                    counter_column=Forum.posts,
                    delta=-1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.total_posts,
                    delta=-1,
                ),
            ),
            EventName.POST_SAVE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Post,
                    counter_column=Post.saves,
                    delta=1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=1,
                ),
            ),
            EventName.POST_UNSAVE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Post,
                    counter_column=Post.saves,
                    delta=-1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=-1,
                ),
            ),
            EventName.POST_VOTE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Post,
                    counter_column=Post.score,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
            ),
            EventName.POST_UNVOTE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Post,
                    counter_column=Post.score,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
            ),
            EventName.COMMENT_CREATE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Post,
                    counter_column=Post.total_comments,
                    delta=1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.total_comments,
                    delta=1,
                ),
            ),
            EventName.COMMENT_DELETE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Post,
                    counter_column=Post.total_comments,
                    delta=-1,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.total_comments,
                    delta=-1,
                ),
            ),
            EventName.COMMENT_REPORT: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Comment,
                    counter_column=Comment.reports,
                    delta=1,
                ),
            ),
            EventName.COMMENT_VOTE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Comment,
                    counter_column=Comment.score,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
            ),
            EventName.COMMENT_UNVOTE: (
                CounterUpdateData.construct_predefined_instance(
                    relation=Comment,
                    counter_column=Comment.score,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
                CounterUpdateData.construct_predefined_instance(
                    relation=User,
                    counter_column=User.aura,
                    delta=NULL_COUNTER_INTEGER_DATA_SENTINEL,
                ),
            ),
        }
    )
)


EVENT_DOWNSTREAM_DELETION_DATA_MAPPING: Final[
    t_downstream_deletion_data_mapping_type
] = MappingProxyType(
    {
        EventName.POST_DELETE: (PostDownstreamCommentDeletionData,),
        EventName.FORUM_DELETE: (
            ForumDownstreamPostDeletionData,
            ForumDownstreamCommentDeletionData,
        ),
        EventName.USER_CLEANUP: (
            UserDownstreamCommentDeletionData,
            UserDownstreamPostDeletionData,
        ),
    }
)
