from typing import Annotated

from pydantic import StringConstraints

# Un nome visibile: senza spazi ai lati e non vuoto.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
