"""An address is fetched only from the public internet."""

import pytest

from scitex_web.public_fetch import is_public_address


@pytest.mark.parametrize(
    "address",
    [
        "100.64.0.1",
        "100.127.255.254",
        "10.0.0.1",
        "172.17.0.1",
        "192.168.1.1",
        "127.0.0.1",
        "169.254.169.254",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fd7a:115c:a1e0::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:100.64.0.1",
        "2002:7f00:1::",
        "2002:a00:5::1",
        "64:ff9b::7f00:1",
        "fec0::1",
        "2002:808:808::1",
        "64:ff9b:1::7f00:1",
        "::ffff:0:7f00:1",
        "::127.0.0.1",
        "5f00::1",
        "::",
        "fe80::1%eth0",
        "no address",
        "",
    ],
)
def test_an_internal_address_is_refused(address):
    # Arrange
    given = address
    # Act
    public = is_public_address(given)
    # Assert
    assert public is False


@pytest.mark.parametrize("address", ["8.8.8.8", "100.63.255.255", "100.128.0.1", "2606:4700:4700::1111"])
def test_a_public_address_is_accepted(address):
    # Arrange
    given = address
    # Act
    public = is_public_address(given)
    # Assert
    assert public is True
