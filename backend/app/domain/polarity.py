from typing import Literal, get_args

Polarity = Literal["higher_is_better", "lower_is_better", "neutral"]
POLARITIES: tuple[str, ...] = get_args(Polarity)
