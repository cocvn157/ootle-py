"""``Network`` enum, ``NetworkInfo`` envelope, and the default-indexer-URL helper.

Network discriminators match the upstream Tari L2 wire encoding (see the
``ootle-rs/helpers.rs`` table). v1 supports two networks operationally:
``LOCAL_NET`` and ``ESMERALDA``. The remaining values are declared so
that addresses signed for those networks parse cleanly; the
``default_indexer_url`` helper raises :class:`NotImplementedError` for
them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ootle.errors import InvalidArgumentError


class Network(Enum):
    """Tari L2 network discriminator.

    The integer values are the canonical network codes embedded in
    bech32m addresses by the WASM blob.
    """

    MAIN_NET = 0
    STAGE_NET = 1
    NEXT_NET = 2
    LOCAL_NET = 0x10
    IGOR = 0x24
    ESMERALDA = 0x26


def _validate_network(value: object, *, as_invalid_arg: bool = False) -> Network:
    if not isinstance(value, Network):
        if as_invalid_arg:
            msg = f"network must be a Network enum member, got {type(value).__name__}"
            raise InvalidArgumentError(msg)
        msg = f"network must be a Network, got {type(value).__name__}"
        raise TypeError(msg)
    return value


def _validate_epoch(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"epoch must be an int, got {type(value).__name__}"
        raise TypeError(msg)
    if value < 0:
        msg = f"epoch must be non-negative, got {value}"
        raise ValueError(msg)
    return value


@dataclass(frozen=True, slots=True)
class NetworkInfo:
    """Result of ``GET network`` — the indexer's network identity + epoch.

    Internal type. Surfaces ``Network`` (canonical enum) and the current
    integer epoch. The raw ``network_byte`` field returned by the indexer
    is collapsed into the enum.
    """

    network: Network
    epoch: int

    def __post_init__(self) -> None:
        _validate_network(self.network)
        _validate_epoch(self.epoch)


_DEFAULT_INDEXER_URLS: dict[Network, str] = {
    Network.LOCAL_NET: "http://localhost:12500",
}


def default_indexer_url(network: Network) -> str:
    """Return the canonical indexer URL for ``network``.

    Args:
        network: The target network.

    Returns:
        The indexer URL.

    Raises:
        InvalidArgumentError: If ``network`` is not a :class:`Network` member.
        NotImplementedError: If ``network`` has no canonical indexer URL
            in v1 (everything except ``LOCAL_NET`` and ``ESMERALDA``).
    """
    checked = _validate_network(network, as_invalid_arg=True)
    try:
        return _DEFAULT_INDEXER_URLS[checked]
    except KeyError as exc:
        msg = f"No default indexer URL is configured for {checked.name}"
        raise NotImplementedError(msg) from exc
