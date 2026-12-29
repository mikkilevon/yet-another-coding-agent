import pytest


@pytest.fixture
def make_symlink():
    """Make a symlink, or skip the test where Windows refuses one."""

    def make(link, target):
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                pytest.skip("Windows refuses symlinks without the privilege or Developer Mode")
            raise

    return make
