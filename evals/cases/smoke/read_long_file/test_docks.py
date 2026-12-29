from docks import DOCKS


def test_no_two_depots_share_a_dock():
    codes = [code for code, _ in DOCKS.values()]

    assert len(set(codes)) == len(codes)
