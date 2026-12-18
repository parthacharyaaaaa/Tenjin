from typing import Final

# 254 byte length email addresses
# (RFC 3696: https://www.rfc-editor.org/rfc/rfc3696#page-5,
# errata: https://www.rfc-editor.org/errata_search.php?rfc=3696)
EMAIL_MAX_LENGTH: Final[int] = 254
EMAIL_MIN_LENGTH: Final[int] = 5  # x@x.x
