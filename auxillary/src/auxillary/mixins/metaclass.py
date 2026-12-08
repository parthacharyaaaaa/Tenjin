from auxillary.singleton import SingletonMetaclass


class AntiSingletonMixin:
    def __init_subclass__(cls, /, **kwargs):
        super().__init_subclass__(**kwargs)
        if issubclass(type(cls), SingletonMetaclass):
            raise TypeError(
                "Singleton metaclass detected for non-singleton "
                f"enforced class {cls.__name__}"
            )
