from auxillary.utils import normalize_optional_datetime
from pydantic import BeforeValidator

string_whitespace_remover = BeforeValidator(lambda x: x.strip())
datetime_utc_normalizer = BeforeValidator(normalize_optional_datetime)
