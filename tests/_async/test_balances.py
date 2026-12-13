"""Account balance helpers — algorithm + walking the component state."""

from __future__ import annotations

from pytest_httpx import HTTPXMock

from ootle._async.client import AsyncOotleClient
from ootle._types.address import ComponentAddress, ResourceAddress
from ootle._types.amount import Amount
from tests._helpers.substates import (
    batch_entry,
    component_value,
    envelope,
    fungible_vault_value,
)

from ._helpers import mock_network

VAULT_TARI = "vault_" + ("aa" * 32)
VAULT_USDT = "vault_" + ("bb" * 32)
RESOURCE_TARI = "resource_" + ("11" * 32)
RESOURCE_USDT = "resource_" + ("22" * 32)
ACCOUNT = ComponentAddress("component_account_one")


async def test_get_account_balance_returns_matching_resource(httpx_mock: HTTPXMock) -> None:
    mock_network(httpx_mock)
    httpx_mock.add_response(
        url=f"http://idx/substates/{ACCOUNT}",
        json=envelope(component_value({RESOURCE_TARI: VAULT_TARI, RESOURCE_USDT: VAULT_USDT})),
    )
    httpx_mock.add_response(
        url="http://idx/substates/fetch",
        method="POST",
        json={
            "substates": {
                VAULT_TARI: batch_entry(fungible_vault_value(RESOURCE_TARI, 100)),
                VAULT_USDT: batch_entry(fungible_vault_value(RESOURCE_USDT, 25)),
            }
        },
    )

    async with AsyncOotleClient.connect("http://idx") as client:
        bal = await client.get_account_balance(ACCOUNT, ResourceAddress(RESOURCE_TARI))
    assert bal == Amount(100)


async def test_get_account_balance_missing_resource_returns_zero(httpx_mock: HTTPXMock) -> None:
    mock_network(httpx_mock)
    httpx_mock.add_response(
        url=f"http://idx/substates/{ACCOUNT}",
        json=envelope(component_value({RESOURCE_TARI: VAULT_TARI})),
    )
    httpx_mock.add_response(
        url="http://idx/substates/fetch",
        method="POST",
        json={"substates": {VAULT_TARI: batch_entry(fungible_vault_value(RESOURCE_TARI, 100))}},
    )

    async with AsyncOotleClient.connect("http://idx") as client:
        bal = await client.get_account_balance(ACCOUNT, ResourceAddress("resource_other"))
    assert bal == Amount(0)


async def test_get_account_balances_returns_all_vaults(httpx_mock: HTTPXMock) -> None:
    mock_network(httpx_mock)
    httpx_mock.add_response(
        url=f"http://idx/substates/{ACCOUNT}",
        json=envelope(component_value({RESOURCE_TARI: VAULT_TARI, RESOURCE_USDT: VAULT_USDT})),
    )
    httpx_mock.add_response(
        url="http://idx/substates/fetch",
        method="POST",
        json={
            "substates": {
                VAULT_TARI: batch_entry(fungible_vault_value(RESOURCE_TARI, 100)),
                VAULT_USDT: batch_entry(fungible_vault_value(RESOURCE_USDT, 25)),
            }
        },
    )

    async with AsyncOotleClient.connect("http://idx") as client:
        balances = await client.get_account_balances(ACCOUNT)
    assert balances == {
        ResourceAddress(RESOURCE_TARI): Amount(100),
        ResourceAddress(RESOURCE_USDT): Amount(25),
    }


async def test_get_account_balances_missing_account_returns_empty(httpx_mock: HTTPXMock) -> None:
    mock_network(httpx_mock)
    httpx_mock.add_response(url=f"http://idx/substates/{ACCOUNT}", status_code=404)

    async with AsyncOotleClient.connect("http://idx") as client:
        balances = await client.get_account_balances(ACCOUNT)
    assert balances == {}


async def test_get_account_balances_sums_multiple_vaults_for_same_resource(
    httpx_mock: HTTPXMock,
) -> None:
    vault_tari_2 = "vault_" + ("cc" * 32)
    mock_network(httpx_mock)
    httpx_mock.add_response(
        url=f"http://idx/substates/{ACCOUNT}",
        json=envelope(
            component_value({"vault_a": VAULT_TARI, "vault_b": vault_tari_2, "usdt": VAULT_USDT})
        ),
    )
    httpx_mock.add_response(
        url="http://idx/substates/fetch",
        method="POST",
        json={
            "substates": {
                VAULT_TARI: batch_entry(fungible_vault_value(RESOURCE_TARI, 100)),
                vault_tari_2: batch_entry(fungible_vault_value(RESOURCE_TARI, 45)),
                VAULT_USDT: batch_entry(fungible_vault_value(RESOURCE_USDT, 25)),
            }
        },
    )

    async with AsyncOotleClient.connect("http://idx") as client:
        balances = await client.get_account_balances(ACCOUNT)
    assert balances == {
        ResourceAddress(RESOURCE_TARI): Amount(145),
        ResourceAddress(RESOURCE_USDT): Amount(25),
    }
    assert isinstance(balances[ResourceAddress(RESOURCE_TARI)], Amount)
